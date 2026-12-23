#!/bin/bash
# Proton Mail Bridge container entrypoint (OpenSpec change deploy-to-coolify, design D4).
#
#   run      (default) Bridge without a terminal, and IMAP forwarded from port 11143 to Bridge's 127.0.0.1:1143.
#            SMTP is not forwarded: the app only reads mail.
#   init     one-time set-up: a GPG key and the `pass` store Bridge keeps its vault key in, usage diagnostics
#            and automatic updates off, then Bridge's own command line (login, info, ...). Run it interactively.
#   cert     print Bridge's TLS certificate (cert.pem), for the app's BRIDGE_CERT_PATH file. The private key
#            exported with it never leaves the container.
#   version  print Bridge's version.
# init and cert start their own Bridge: stop the running one first (only one may use the volume).
set -euo pipefail

IMAP_PORT=1143
FORWARD_PORT=11143

keychain_ready() {
    [ -f "${HOME}/.password-store/.gpg-id" ]
}

case "${1:-run}" in
    init)
        if ! keychain_ready; then
            echo "Creating the GPG key and the pass store for Bridge's vault key..."
            # No passphrase: Bridge must start unattended. The volume is what protects it (see README).
            gpg --batch --pinentry-mode loopback --passphrase '' \
                --quick-generate-key "Proton Mail Bridge (ynab-flow) <bridge@localhost>" default default never
            fingerprint="$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr:/ {print $10; exit}')"
            pass init "${fingerprint}"
            # The image pins Bridge's version (updates come from a rebuild), and diagnostics stay off
            printf 'telemetry disable\nupdates autoupdates disable\nexit\n' | bridge --cli >/dev/null 2>&1
        fi
        exec bridge --cli
        ;;
    run)
        if ! keychain_ready; then
            echo "Bridge is not set up: run this image once with 'init' (see deploy/bridge/README.md)." >&2
            exit 1
        fi
        bridge --noninteractive &
        bridge_pid=$!
        # Bridge listens on loopback only; the forwarder is what other containers reach
        socat TCP-LISTEN:${FORWARD_PORT},fork,reuseaddr TCP:127.0.0.1:${IMAP_PORT} &
        socat_pid=$!
        trap 'kill -TERM "${bridge_pid}" "${socat_pid}" 2>/dev/null; wait' TERM INT
        # If either process ends, stop the container so the platform restarts it
        set +e
        wait -n "${bridge_pid}" "${socat_pid}"
        status=$?
        kill -TERM "${bridge_pid}" "${socat_pid}" 2>/dev/null
        wait
        exit "${status}"
        ;;
    cert)
        if ! keychain_ready; then
            echo "Bridge is not set up: run this image once with 'init' first." >&2
            exit 1
        fi
        # Bridge v3 keeps its certificate in the vault; its CLI exports it with the private key, which is
        # removed with the temporary directory
        export_dir="$(mktemp -d)"
        trap 'rm -rf "${export_dir}"' EXIT
        printf 'cert export\n%s\nexit\n' "${export_dir}" | bridge --cli >/dev/null 2>&1 || true
        if [ ! -s "${export_dir}/cert.pem" ]; then
            echo "The certificate could not be exported. Is the running Bridge stopped?" >&2
            exit 1
        fi
        cat "${export_dir}/cert.pem"
        ;;
    version)
        exec bridge --version
        ;;
    *)
        echo "Usage: bridge-entrypoint [run|init|cert|version]" >&2
        exit 2
        ;;
esac
