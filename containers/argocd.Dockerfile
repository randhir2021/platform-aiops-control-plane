FROM quay.io/argoproj/argocd:v3.6.6@sha256:f9e5538c04b2939ba54b4b880af4eeefd5cd8a87b4c64c8eb7bafb2e7fa057dc
USER 0
# The project allows a plain JSON directory only; these unused tools had HIGH findings.
RUN rm /usr/local/bin/git-lfs /usr/local/bin/kustomize
USER 999
