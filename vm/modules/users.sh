if ! id sandbox &>/dev/null; then
    useradd --create-home --shell /bin/bash --user-group sandbox
fi
[[ $(id -Gn sandbox) == sandbox && $(id -u sandbox) -ge 1000 ]] || fail 'Unexpected sandbox privileges'
usermod --lock sandbox
for file in /etc/subuid /etc/subgid; do
    awk -F: '$1=="sandbox" && $3>=65536 {ok=1} END{exit !ok}' "$file" || fail "No subordinate range in $file"
done
uid=$(id -u sandbox)
as_user() {
    runuser -u sandbox -- env -i HOME=/home/sandbox USER=sandbox LOGNAME=sandbox \
        PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin XDG_RUNTIME_DIR="/run/user/$uid" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@"
}
