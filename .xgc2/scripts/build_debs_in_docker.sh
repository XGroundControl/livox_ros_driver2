#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DOCKER_IMAGE="${DOCKER_IMAGE:-ghcr.io/xgc-team/xgc2-images/xgc2-build-focal-full-noetic:1.0.11@sha256:6b1d4d63de788034a79c7e5531f93a48e25aaf0e62a8f839d7adcc37d438c99c}"
WORK_DIR="${WORK_DIR:-${REPO_ROOT}/.work/docker}"
OUTPUT_DIR="${OUTPUT_DIR:-${REPO_ROOT}/debs}"
INSTALL_CHECK="${INSTALL_CHECK:-true}"
SDK_ARCHIVE="${LIVOX_SDK_ARCHIVE:-}"
OFFLINE=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image)
      DOCKER_IMAGE="$2"
      shift 2
      ;;
    --work-dir)
      WORK_DIR="$2"
      shift 2
      ;;
    --output-dir)
      OUTPUT_DIR="$2"
      shift 2
      ;;
    --sdk-archive)
      SDK_ARCHIVE="$2"
      shift 2
      ;;
    --offline)
      OFFLINE=true
      shift
      ;;
    --skip-install-check)
      INSTALL_CHECK=false
      shift
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "$SDK_ARCHIVE" ]]; then
  if [[ "$OFFLINE" == true ]]; then
    echo "--offline requires --sdk-archive or LIVOX_SDK_ARCHIVE" >&2
    exit 1
  fi
  # The normal CI path still uses the official upstream, but only for the locked commit.
  sdk_ref="$(python3 "${SCRIPT_DIR}/sdk_input.py" /dev/null ref)"
  read -r sdk_repo sdk_commit <<< "$sdk_ref"
  sdk_tmp="$(mktemp -d)"
  trap 'rm -rf -- "$sdk_tmp"' EXIT
  sdk_git() {
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ALLOW_PROTOCOL=https \
      GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/bin/false git "$@"
  }
  sdk_git init --quiet --bare --template= "$sdk_tmp/repo"
  sdk_git -C "$sdk_tmp/repo" fetch --quiet --depth=1 --no-tags "$sdk_repo" "$sdk_commit"
  SDK_ARCHIVE="$sdk_tmp/sdk.tar"
  sdk_git -c tar.umask=0002 -C "$sdk_tmp/repo" archive --format=tar "$sdk_commit" > "$SDK_ARCHIVE"
fi

# Check the lock and all notices before touching Docker or output directories.
python3 "${SCRIPT_DIR}/sdk_input.py" "${SDK_ARCHIVE}" check
SDK_ARCHIVE="$(realpath -- "${SDK_ARCHIVE}")"
mkdir -p "${OUTPUT_DIR}"

run_args=()
if [[ "${OFFLINE}" == true ]]; then
  if [[ ! "$DOCKER_IMAGE" =~ ^sha256:[0-9a-f]{64}$ ]] ||
     [[ $(docker image inspect --format '{{.Id}} {{.Os}}' "$DOCKER_IMAGE") != "$DOCKER_IMAGE linux" ]]; then
    echo "--offline requires an existing full Linux image ID" >&2
    exit 1
  fi
  run_args+=(--runtime=runc --read-only --ipc=private --user "$(id -u):$(id -g)"
    --cap-drop=ALL --security-opt=no-new-privileges --cpus=1.5 --memory=2500000000 --memory-swap=2500000000
    --pids-limit=128 --tmpfs /tmp:rw,nosuid,nodev,exec,size=256m,mode=1777
    --tmpfs /workspace/work:rw,nosuid,nodev,exec,size=768m,mode=1777 --log-driver=none
    -e HOME=/tmp -e NVIDIA_VISIBLE_DEVICES=void -e BUILD_JOBS=1)
else
  mkdir -p "${WORK_DIR}"
  run_args+=(-v "${WORK_DIR}:/workspace/work")
  docker pull "${DOCKER_IMAGE}"
fi

docker run --rm --pull=never --network=none --no-healthcheck "${run_args[@]}" \
  -e DEBIAN_FRONTEND=noninteractive \
  -e INSTALL_CHECK="${INSTALL_CHECK}" -e OFFLINE="${OFFLINE}" \
  -e SOURCE_DATE_EPOCH \
  -v "${SDK_ARCHIVE}:/workspace/sdk.tar:ro" \
  -v "${REPO_ROOT}:/workspace/repo:ro" \
  -v "${OUTPUT_DIR}:/workspace/out" \
  --entrypoint /bin/bash "${DOCKER_IMAGE}" --noprofile --norc -c '
    set -euo pipefail
    export DEBIAN_FRONTEND=noninteractive LC_ALL=C TZ=UTC
    umask 022

    dpkg-query -W libapr1-dev libpcl-dev ros-noetic-pcl-ros >/dev/null

    tools=/workspace/repo/.xgc2/scripts
    work=/workspace/work/livox-build
    mkdir "$work"
    trap "rm -rf -- \"$work\"" EXIT
    jobs="${BUILD_JOBS:-$(nproc)}"
    python3 "$tools/sdk_input.py" /workspace/sdk.tar prepare "$work/sdk"
    export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(stat -c %Y "$work/sdk/CMakeLists.txt")}"
    cmake -S "$work/sdk" -B "$work/sdk-build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local
    cmake --build "$work/sdk-build" --parallel "$jobs" --target livox_lidar_sdk_static
    prefix="$work/sdk-install/usr/local"
    mkdir -p "$prefix/lib" "$prefix/include"
    install -m 0644 "$work/sdk-build/sdk_core/liblivox_lidar_sdk_static.a" "$prefix/lib/"
    install -m 0644 "$work/sdk/include/"livox_lidar_{api,def,cfg}.h "$prefix/include/"
    library="$prefix/lib/liblivox_lidar_sdk_static.a"
    test -f "$library"
    test -f "$prefix/include/livox_lidar_api.h"
    test -f "$prefix/include/livox_lidar_def.h"

    mkdir -p "$work/src/livox_ros_driver2"
    rsync -a --exclude=/.git --exclude=/.work --exclude=/debs --exclude=/.xgc2/inputs \
      /workspace/repo/ "$work/src/livox_ros_driver2/"
    cp "$work/src/livox_ros_driver2/package_ROS1.xml" "$work/src/livox_ros_driver2/package.xml"

    cd "$work"
    set +u
    source /opt/ros/noetic/setup.bash
    set -u
    cmake_args=(-DROS_EDITION=ROS1 -DCMAKE_INSTALL_PREFIX=/opt/ros/noetic -DCATKIN_ENABLE_TESTING=OFF
      -DCMAKE_BUILD_TYPE=Release -DLIVOX_LIDAR_SDK_LIBRARY:FILEPATH="$library"
      -DLIVOX_LIDAR_SDK_INCLUDE_DIR:PATH="$prefix/include")
    catkin_make -j"$jobs" "${cmake_args[@]}"
    DESTDIR="$work/install-root" catkin_make -j"$jobs" install "${cmake_args[@]}"
    python3 "$tools/sdk_input.py" /workspace/sdk.tar stamp "$work/install-root" "$library" \
      "$work/build/livox_ros_driver2/CMakeFiles/livox_ros_driver2_node.dir/link.txt"

    deb=$("$tools/package_debs.sh" --install-root "$work/install-root" \
      --sdk-archive /workspace/sdk.tar --output-dir /workspace/out)
    test -f "$deb"
    if [[ "${INSTALL_CHECK}" == "true" ]]; then
      if [[ "$OFFLINE" == true ]]; then
        installed="$work/installed"
        mkdir -p "$installed/var/lib/dpkg/"{info,updates,triggers,parts}
        mkdir -p "$installed/var/log"
        cp /var/lib/dpkg/status "$installed/var/lib/dpkg/status"
        cp /var/lib/dpkg/info/*.list "$installed/var/lib/dpkg/info/"
        fakeroot dpkg --root="$installed" --force-not-root --log="$installed/var/log/dpkg.log" \
          --path-exclude="/usr/share/doc/*" --path-include="/usr/share/doc/*/copyright" -i "$deb"
        "$tools/check_installed_packages.sh" "$installed"
      else
        apt-get install -y --no-download --no-remove "$deb"
        "$tools/check_installed_packages.sh"
      fi
    fi
  '

echo "Debian package output:"
find "${OUTPUT_DIR}" -maxdepth 1 -type f -name "*.deb" -print | sort
