# infra/ and k8s/ — Terraform and Kubernetes manifests

- Never run terraform apply or destroy, or kubectl apply; only fmt, validate and plan. The developer applies.
- No credentials in files; AWS access is through GitHub OIDC or the developer's local profile.
- Reuse FraudStream modules; tag every resource project=cartwise.
- Everything must be removable by terraform destroy.
