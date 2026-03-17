package normalizer

import (
	"time"

	appsv1 "k8s.io/api/apps/v1"
)

// NormalizeDeployment converts a raw appsv1.Deployment into a ResourceFact.
func NormalizeDeployment(d *appsv1.Deployment) ResourceFact {
	desired := int32(0)
	if d.Spec.Replicas != nil {
		desired = *d.Spec.Replicas
	}

	ready := d.Status.ReadyReplicas
	updated := d.Status.UpdatedReplicas
	available := d.Status.AvailableReplicas

	image := ""
	if len(d.Spec.Template.Spec.Containers) > 0 {
		image = d.Spec.Template.Spec.Containers[0].Image
	}

	rolloutProgressing := desired > 0 && (updated < desired || available < desired)
	paused := d.Spec.Paused
	healthy := ready >= desired && desired > 0

	genMatch := d.Status.ObservedGeneration == d.Generation

	facts := map[string]any{
		"desired":              desired,
		"ready":                ready,
		"updated":              updated,
		"available":            available,
		"observed_generation":  d.Status.ObservedGeneration,
		"spec_generation":      d.Generation,
		"generation_match":     genMatch,
		"rollout_progressing":  rolloutProgressing,
		"paused":               paused,
		"image":                image,
	}

	return ResourceFact{
		Namespace:       d.Namespace,
		Kind:            "Deployment",
		Name:            d.Name,
		UID:             string(d.UID),
		ResourceVersion: d.ResourceVersion,
		Ready:           healthy,
		Healthy:         healthy,
		Image:           image,
		Facts:           facts,
		ObservedAt:      time.Now().UTC(),
	}
}
