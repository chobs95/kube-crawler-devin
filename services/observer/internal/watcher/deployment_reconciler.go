package watcher

import (
	"context"

	"go.uber.org/zap"
	appsv1 "k8s.io/api/apps/v1"
	"k8s.io/apimachinery/pkg/runtime"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/manager"

	"github.com/clear-route/kube-crawler/observer/internal/normalizer"
)

type deploymentReconciler struct {
	client.Client
	scheme *runtime.Scheme
	deps   Deps
}

func registerDeploymentWatcher(mgr manager.Manager, deps Deps) error {
	return ctrl.NewControllerManagedBy(mgr).
		For(&appsv1.Deployment{}).
		Complete(&deploymentReconciler{
			Client: mgr.GetClient(),
			scheme: mgr.GetScheme(),
			deps:   deps,
		})
}

func (r *deploymentReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var d appsv1.Deployment
	if err := r.Get(ctx, req.NamespacedName, &d); err != nil {
		if client.IgnoreNotFound(err) == nil {
			handleDelete(ctx, req.Namespace, "Deployment", req.Name, r.deps)
			return ctrl.Result{}, nil
		}
		return ctrl.Result{}, err
	}

	fact := normalizer.NormalizeDeployment(&d)
	handleResourceFact(ctx, fact, r.deps)

	r.deps.Log.Debug("reconciled deployment",
		zap.String("namespace", d.Namespace),
		zap.String("name", d.Name),
	)

	return ctrl.Result{}, nil
}
