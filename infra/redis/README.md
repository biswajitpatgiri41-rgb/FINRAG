# Redis

Local development uses the digest-pinned Redis 7.4 image in root Compose with
AOF persistence, a named data volume, a `redis-cli ping` healthcheck and a
loopback-only published port. Authentication is not enabled in this
local-only profile.

FINRAG's current worker polls database-backed jobs; Redis is not a verified
production queue or lock service. A remote deployment must configure
authentication, private networking, ACLs, persistence and recovery according
to its managed Redis service.
