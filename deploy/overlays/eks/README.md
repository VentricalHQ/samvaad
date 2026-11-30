# EKS overlay (not implemented)

This folder is a stub. It describes what the EKS overlay needs; no real EKS resources are defined yet.

Reuse `../../base` and add:

- **Image**: push `voice-agent` to ECR and set `images:` to the ECR repo and an immutable tag (no `imagePullPolicy: Never`).
- **Ingress**: an ALB Ingress (AWS Load Balancer Controller, `ingressClassName: alb`) in front of the `voice-agent` Service (port 80).
  - **HTTPS is mandatory.** The operator's browser captures the microphone, and browsers only allow that in a secure context.
  - Terminate TLS on the ALB with an ACM certificate (`alb.ingress.kubernetes.io/certificate-arn`),
    `listen-ports: [{"HTTPS":443}]`, and redirect HTTP to HTTPS.
  - Keep the idle timeout above the call length (`alb.ingress.kubernetes.io/load-balancer-attributes: idle_timeout.timeout_seconds=3600`):
    the console uses SSE and the audio uses a WebSocket, and both are long-lived.
  - Health check path: `/api/health`.
- **Service**: stays `ClusterIP`; with `alb.ingress.kubernetes.io/target-type: ip`.
- **Secret**: create `voice-agent-secrets` (SARVAM_API_KEY, optional VOICE_ID) from AWS Secrets Manager (External Secrets Operator or the CSI driver), not from a file in git.
- **Line audio**: the image has no pre-generated WAVs (`ASSETS_DIR=/data/assets/lines` on the PVC). Run `python scripts/generate_lines.py` (with `--voice clone` when `VOICE_ID` is set) once as a one-off Job that mounts the same PVC and uses `voice-agent-secrets`. It skips existing files, so rerunning is safe.
- **Storage**: the base PVC uses the default storage class; on EKS use a gp3 EBS class. It is ReadWriteOnce, so keep one replica and `Recreate`.
