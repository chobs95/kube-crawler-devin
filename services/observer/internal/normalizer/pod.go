package normalizer

import (
	"time"

	corev1 "k8s.io/api/core/v1"
)

// NormalizePod converts a raw corev1.Pod into a ResourceFact.
func NormalizePod(pod *corev1.Pod) ResourceFact {
	restartCount := int32(0)
	image := ""
	waitingReason := ""
	readinessReady := podReadinessReady(pod)

	if len(pod.Spec.Containers) > 0 {
		image = pod.Spec.Containers[0].Image
	}

	for _, cs := range pod.Status.ContainerStatuses {
		restartCount += cs.RestartCount
		if cs.State.Waiting != nil && waitingReason == "" {
			waitingReason = cs.State.Waiting.Reason
		}
	}

	healthy := pod.Status.Phase == corev1.PodRunning && readinessReady

	ownerKind, ownerName := extractOwner(pod.OwnerReferences)

	startTime := ""
	if pod.Status.StartTime != nil {
		startTime = pod.Status.StartTime.UTC().Format(time.RFC3339)
	}

	facts := map[string]any{
		"phase":           string(pod.Status.Phase),
		"reason":          pod.Status.Reason,
		"readiness_ready": readinessReady,
		"container_count": len(pod.Spec.Containers),
		"restart_count":   restartCount,
		"waiting_reason":  waitingReason,
		"image":           image,
		"start_time":      startTime,
	}

	return ResourceFact{
		Namespace:       pod.Namespace,
		Kind:            "Pod",
		Name:            pod.Name,
		UID:             string(pod.UID),
		ResourceVersion: pod.ResourceVersion,
		Phase:           string(pod.Status.Phase),
		Ready:           readinessReady,
		Healthy:         healthy,
		RestartCount:    restartCount,
		Image:           image,
		OwnerKind:       ownerKind,
		OwnerName:       ownerName,
		NodeName:        pod.Spec.NodeName,
		Facts:           facts,
		ObservedAt:      time.Now().UTC(),
	}
}

func podReadinessReady(pod *corev1.Pod) bool {
	for _, cond := range pod.Status.Conditions {
		if cond.Type == corev1.PodReady {
			return cond.Status == corev1.ConditionTrue
		}
	}
	return false
}
