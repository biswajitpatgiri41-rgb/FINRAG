# Qdrant

Local development uses the digest-pinned Qdrant v1.21.0 image in root Compose,
a named storage volume, a readiness healthcheck and a loopback-only published
port. The local profile does not enable API-key authentication.

Collection dimension/version separation and workspace filters are implemented
in the shared core, but live Qdrant indexing, recovery and tenant-filter
behavior were not tested in this environment. A remote deployment must enable
authentication, private networking, persistence, backups and resource limits.
