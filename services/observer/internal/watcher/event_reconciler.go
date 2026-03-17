package watcher

import (
	"context"

	"go.uber.org/zap"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/runtime"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/manager"

	"github.com/clear-route/kube-crawler/observer/internal/normalizer"
)

type eventReconciler struct {
	client.Client
	scheme *runtime.Scheme
	deps   Deps
}

func registerEventWatcher(mgr manager.Manager, deps Deps) error {
	return ctrl.NewControllerManagedBy(mgr).
		For(&corev1.Event{}).
		Complete(&eventReconciler{
			Client: mgr.GetClient(),
			scheme: mgr.GetScheme(),
			deps:   deps,
		})
}

func (r *eventReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var e corev1.Event
	if err := r.Get(ctx, req.NamespacedName, &e); err != nil {
		// Events auto-expire; not-found is normal
		return ctrl.Result{}, client.IgnoreNotFound(err)
	}

	fact := normalizer.NormalizeEvent(&e)
	if err := r.deps.PG.UpsertEvent(ctx, fact); err != nil {
		r.deps.Log.Error("pg upsert event", zap.Error(err))
	}

	return ctrl.Result{}, nil
}
