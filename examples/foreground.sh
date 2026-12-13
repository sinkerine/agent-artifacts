#!/bin/sh
# Use the Nix-built executable; replace with your config path.
exec agent-artifacts serve --config "${AGENT_ARTIFACTS_CONFIG:?Set an absolute config path}"
