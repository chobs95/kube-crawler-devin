// Package watcher sets up controller-runtime informers for each resource type
// and routes events to the normalizer + store.
package watcher

import (
	"context"

	"go.uber.org/zap"
	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	"sigs.k8s.io/controller-runtime/pkg/manager"

	"github.com/clear-route/kube-crawler/observer/internal/normalizer"
	"github.com/clear-route/kube-crawler/observer/internal/store"
)

// Deps groups the downstream stores passed to each handler.
type Deps struct {
	PG    *store.PGStore
	Redis *store.RedisStore
	Log   *zap.Logger
}

// RegisterAll registers reconcilers for all supported resource types.
// Each reconciler is a controller-runtime reconciler that responds to informer events.
func RegisterAll(mgr manager.Manager, deps Deps) error {
	if err := registerPodWatcher(mgr, deps); err != nil {
		return err
	}
	if err := registerDeploymentWatcher(mgr, deps); err != nil {
		return err
	}
	if err := registerEventWatcher(mgr, deps); err != nil {
		return err
	}
	if err := registerNodeWatcher(mgr, deps); err != nil {
		return err
	}
	// Phase 2: StatefulSets, Jobs, CronJobs, PVCs
	return nil
}

// handleResourceFact persists a ResourceFact to both Postgres and Redis.
func handleResourceFact(ctx context.Context, f normalizer.ResourceFact, deps Deps) {
	if err := deps.PG.UpsertResource(ctx, f); err != nil {
		deps.Log.Error("pg upsert resource", zap.Error(err),
			zap.String("kind", f.Kind), zap.String("name", f.Name))
	}
	if err := deps.Redis.CacheResource(ctx, f); err != nil {
		deps.Log.Warn("redis cache resource", zap.Error(err))
	}
	if err := deps.Redis.PublishChange(ctx, normalizer.ChangeEvent{
		Kind:      f.Kind,
		Namespace: f.Namespace,
		Name:      f.Name,
		Action:    "updated",
	}); err != nil {
		deps.Log.Warn("redis publish change", zap.Error(err))
	}
}

// handleDelete removes a resource from both stores.
func handleDelete(ctx context.Context, namespace, kind, name string, deps Deps) {
	if err := deps.PG.DeleteResource(ctx, namespace, kind, name); err != nil {
		deps.Log.Error("pg delete resource", zap.Error(err))
	}
	if err := deps.Redis.DeleteCachedResource(ctx, namespace, kind, name); err != nil {
		deps.Log.Warn("redis delete resource", zap.Error(err))
	}
	if err := deps.Redis.PublishChange(ctx, normalizer.ChangeEvent{
		Kind:      kind,
		Namespace: namespace,
		Name:      name,
		Action:    "deleted",
	}); err != nil {
		deps.Log.Warn("redis publish delete", zap.Error(err))
	}
}

// objectKind returns the Kind string for supported runtime.Objects.
func objectKind(obj any) string {
	switch obj.(type) {
	case *corev1.Pod:
		return "Pod"
	case *appsv1.Deployment:
		return "Deployment"
	case *corev1.Event:
		return "Event"
	case *corev1.Node:
		return "Node"
	}
	return "Unknown"
}
