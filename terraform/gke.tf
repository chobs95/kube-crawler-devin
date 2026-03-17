provider "google" {
  project = var.project_id
  region  = var.region
}

# VPC
resource "google_compute_network" "vpc" {
  name                    = var.vpc
  auto_create_subnetworks = false
}

# Subnet
resource "google_compute_subnetwork" "subnet" {
  name          = var.subnet
  region        = var.region
  network       = google_compute_network.vpc.name
  ip_cidr_range = var.subnet-ip-cidr-range

  depends_on = [ google_compute_network.vpc ]
}

# GKE Cluster
resource "google_container_cluster" "gke" {
  name        = var.k8s-cluster
  project     = var.project_id
  location    = var.zone
  network     = var.vpc
  subnetwork  = var.subnet

  initial_node_count       = var.k8s-nodes
  remove_default_node_pool = false

  node_config {
    machine_type = var.machine_type
    disk_size_gb = var.disk_size_gb
  }

  depends_on = [ google_compute_subnetwork.subnet ]
}
