output "cluster" {
  value       = google_container_cluster.gke.name
  description = "Name of the GKE Cluster"
}

output "zone" {
  value       = google_container_cluster.gke.location
  description = "Zone of the GKE Cluster"
}

output "project" {
  value       = var.project_id
  description = "Project containing the GKE Cluster"
}
