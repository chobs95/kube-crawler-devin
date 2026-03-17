package watcher

import (
	"context"
	"time"

	"go.uber.org/zap"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/runtime"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/manager"

	"github.com/clear-route/kube-crawler/observer/internal/normalizer"
)

type nodeReconciler struct {
	client.Client
	scheme *runtime.Scheme
	deps   Deps
}

func registerNodeWatcher(mgr manager.Manager, deps Deps) error {
	return ctrl.NewControllerManagedBy(mgr).
		For(&corev1.Node{}).
		Complete(&nodeReconciler{
			Client: mgr.GetClient(),
			scheme: mgr.GetScheme(),
			deps:   deps,
		})
}

func (r *nodeReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var node corev1.Node
	if err := r.Get(ctx, req.NamespacedName, &node); err != nil {
		return ctrl.Result{}, client.IgnoreNotFound(err)
	}

	fact := normalizeNode(&node)
	if err := r.deps.PG.UpsertNode(ctx, fact); err != nil {
		r.deps.Log.Error("pg upsert node", zap.Error(err), zap.String("node", node.Name))
	}

	return ctrl.Result{}, nil
}

func normalizeNode(node *corev1.Node) normalizer.NodeFact {
	ready := false
	pressureMem, pressureDisk, pressurePID := false, false, false

	for _, cond := range node.Status.Conditions {
		switch cond.Type {
		case corev1.NodeReady:
			ready = cond.Status == corev1.ConditionTrue
		case corev1.NodeMemoryPressure:
			pressureMem = cond.Status == corev1.ConditionTrue
		case corev1.NodeDiskPressure:
			pressureDisk = cond.Status == corev1.ConditionTrue
		case corev1.NodePIDPressure:
			pressurePID = cond.Status == corev1.ConditionTrue
		}
	}

	taints := make([]normalizer.TaintFact, 0, len(node.Spec.Taints))
	for _, t := range node.Spec.Taints {
		taints = append(taints, normalizer.TaintFact{
			Key:    t.Key,
			Value:  t.Value,
			Effect: string(t.Effect),
		})
	}

	capacity := resourceListToMap(node.Status.Capacity)
	allocatable := resourceListToMap(node.Status.Allocatable)

	return normalizer.NodeFact{
		Name:           node.Name,
		Ready:          ready,
		Schedulable:    !node.Spec.Unschedulable,
		PressureMemory: pressureMem,
		PressureDisk:   pressureDisk,
		PressurePID:    pressurePID,
		Taints:         taints,
		Capacity:       capacity,
		Allocatable:    allocatable,
		ObservedAt:     time.Now().UTC(),
	}
}

func resourceListToMap(rl corev1.ResourceList) map[string]string {
	m := make(map[string]string, len(rl))
	for k, v := range rl {
		m[string(k)] = v.String()
	}
	return m
}
