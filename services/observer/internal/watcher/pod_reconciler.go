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

type podReconciler struct {
	client.Client
	scheme *runtime.Scheme
	deps   Deps
}

func registerPodWatcher(mgr manager.Manager, deps Deps) error {
	return ctrl.NewControllerManagedBy(mgr).
		For(&corev1.Pod{}).
		Complete(&podReconciler{
			Client: mgr.GetClient(),
			scheme: mgr.GetScheme(),
			deps:   deps,
		})
}

func (r *podReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var pod corev1.Pod
	if err := r.Get(ctx, req.NamespacedName, &pod); err != nil {
		if client.IgnoreNotFound(err) == nil {
			// Pod deleted
			handleDelete(ctx, req.Namespace, "Pod", req.Name, r.deps)
			return ctrl.Result{}, nil
		}
		return ctrl.Result{}, err
	}

	fact := normalizer.NormalizePod(&pod)
	handleResourceFact(ctx, fact, r.deps)

	r.deps.Log.Debug("reconciled pod",
		zap.String("namespace", pod.Namespace),
		zap.String("name", pod.Name),
		zap.String("phase", string(pod.Status.Phase)),
	)

	return ctrl.Result{}, nil
}
