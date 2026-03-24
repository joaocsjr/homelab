#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Post-install: deploy Calico, MetalLB, Longhorn, Nginx Ingress
# Run from the ansible/ directory after site.yml completes.
# Requires: kubectl, helm (configured with kubeconfig from ../kubeconfig)
# ---------------------------------------------------------------------------
set -euo pipefail

export KUBECONFIG="$(dirname "$0")/../kubeconfig"

echo "==> Waiting for nodes to be Ready..."
kubectl wait --for=condition=Ready node --all --timeout=300s

echo "==> Installing Calico..."
kubectl create -f https://raw.githubusercontent.com/projectcalico/calico/v3.28.0/manifests/tigera-operator.yaml
kubectl apply -f manifests/calico/installation.yaml
kubectl wait --for=condition=Available --timeout=300s -n calico-system deployment/calico-kube-controllers

echo "==> Installing MetalLB..."
kubectl apply -f https://raw.githubusercontent.com/metallb/metallb/v0.14.8/config/manifests/metallb-native.yaml
kubectl wait --for=condition=Ready pod -l app=metallb -n metallb-system --timeout=120s
kubectl apply -f manifests/metallb/ipaddresspool.yaml

echo "==> Installing Longhorn..."
helm repo add longhorn https://charts.longhorn.io
helm repo update
helm upgrade --install longhorn longhorn/longhorn \
  --namespace longhorn-system \
  --create-namespace \
  --values manifests/longhorn/values.yaml \
  --wait --timeout 10m

echo "==> Installing Nginx Ingress..."
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm repo update
helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx \
  --namespace ingress-nginx \
  --create-namespace \
  --values manifests/ingress-nginx/values.yaml \
  --wait --timeout 5m

echo ""
echo "==> Cluster ready!"
kubectl get nodes -o wide
echo ""
echo "Longhorn UI: http://longhorn.cacttus.us (via Ingress)"
echo "API Server:  https://192.168.15.240:6443"
