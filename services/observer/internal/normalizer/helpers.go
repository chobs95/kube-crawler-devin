package normalizer

import metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"

// extractOwner returns the first owner reference kind and name, if present.
func extractOwner(owners []metav1.OwnerReference) (kind, name string) {
	for _, o := range owners {
		if o.Controller != nil && *o.Controller {
			return o.Kind, o.Name
		}
	}
	if len(owners) > 0 {
		return owners[0].Kind, owners[0].Name
	}
	return "", ""
}
