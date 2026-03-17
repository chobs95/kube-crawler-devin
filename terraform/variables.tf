variable "project_id" {
  description = "GCP Project ID for K8s Cluster"
}

variable "k8s-cluster" {
  description = "Name for K8s Cluster"
}

variable "vpc" {
  description = "Name for VPC"
}

variable "subnet" {
  description = "Name for Subnet"
}

variable "zone" {
  description = "GCP Zone for K8s Cluster"
}

variable "region" {
  description = "GCP Region for K8s Cluster"
}

variable "subnet-ip-cidr-range" {
  description = "IP CIDR Range for the Subnet"
}

variable "k8s-nodes" {
  description = "Number of Nodes for the K8s Cluste"
}

variable "disk_size_gb" {
  description = "Disk Size for the K8s Nodes"
}

variable "machine_type" {
  description = "Machine Type for the K8s Nodes"
}
