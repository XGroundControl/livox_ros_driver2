#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

INSTALL_ROOT=""
OUTPUT_DIR=""
SDK_ARCHIVE="${LIVOX_SDK_ARCHIVE:-}"
ROS_DISTRO="${ROS_DISTRO:-noetic}"
ARCH="$(dpkg --print-architecture)"
PACKAGE="ros-noetic-livox-ros-driver2"
ROS_PACKAGE="livox_ros_driver2"
PREFIX="/opt/ros/${ROS_DISTRO}"
BUILD_DIR="$(mktemp -d)"
DEB_TMP=""

product_version() {
  awk -F': *' '/^version:[[:space:]]*/ {print $2; exit}' "${REPO_ROOT}/.xgc2/product.yml"
}

VERSION="$(product_version)"
if [[ -z "${VERSION}" ]]; then
  echo "missing .xgc2/product.yml version" >&2
  exit 1
fi

cleanup() {
  rm -rf -- "${BUILD_DIR}"
  if [[ -n "${DEB_TMP}" ]]; then rm -f -- "${DEB_TMP}"; fi
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-root)
      INSTALL_ROOT="$2"
      shift 2
      ;;
    --sdk-archive)
      SDK_ARCHIVE="$2"
      shift 2
      ;;
    --output-dir)
      OUTPUT_DIR="$2"
      shift 2
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "${INSTALL_ROOT}" || -z "${OUTPUT_DIR}" || -z "${SDK_ARCHIVE}" ]]; then
  echo "--install-root, --output-dir and --sdk-archive are required" >&2
  exit 1
fi

python3 "${SCRIPT_DIR}/sdk_input.py" "${SDK_ARCHIVE}" copyright "${INSTALL_ROOT}" "${BUILD_DIR}/copyright"

pkg_root="${BUILD_DIR}/${PACKAGE}"
mkdir -p "${pkg_root}/DEBIAN" "${pkg_root}/usr/share/doc/${PACKAGE}"

copy_path() {
  local src="$1"
  if [[ -e "${src}" ]]; then
    mkdir -p "${pkg_root}$(dirname "${src#${INSTALL_ROOT}}")"
    cp -a "${src}" "${pkg_root}${src#${INSTALL_ROOT}}"
  fi
}

copy_path "${INSTALL_ROOT}${PREFIX}/share/${ROS_PACKAGE}"
copy_path "${INSTALL_ROOT}${PREFIX}/include/${ROS_PACKAGE}"
copy_path "${INSTALL_ROOT}${PREFIX}/lib/${ROS_PACKAGE}"
copy_path "${INSTALL_ROOT}${PREFIX}/share/gennodejs/ros/${ROS_PACKAGE}"
copy_path "${INSTALL_ROOT}${PREFIX}/share/common-lisp/ros/${ROS_PACKAGE}"
copy_path "${INSTALL_ROOT}${PREFIX}/share/roseus/ros/${ROS_PACKAGE}"

if [[ ! -d "${pkg_root}${PREFIX}/share/${ROS_PACKAGE}" ]]; then
  echo "missing installed share directory for ${ROS_PACKAGE}" >&2
  exit 1
fi
if [[ ! -x "${pkg_root}${PREFIX}/lib/${ROS_PACKAGE}/livox_ros_driver2_node" ]]; then
  echo "missing installed livox_ros_driver2_node" >&2
  exit 1
fi
if [[ ! -f "${pkg_root}${PREFIX}/include/${ROS_PACKAGE}/CustomMsg.h" ]]; then
  echo "missing generated CustomMsg header" >&2
  exit 1
fi

cat > "${pkg_root}/DEBIAN/control" <<EOF
Package: ${PACKAGE}
Version: ${VERSION}
Section: misc
Priority: optional
Architecture: ${ARCH}
Maintainer: XGroundControl Maintainers <apt@xgroundcontrol.com>
Depends: libapr1, ros-noetic-message-runtime, ros-noetic-pcl-ros, ros-noetic-rosbag, ros-noetic-roscpp, ros-noetic-rospy, ros-noetic-sensor-msgs, ros-noetic-std-msgs
Description: Livox ROS Driver 2 for ROS Noetic
 ROS1 driver node, launch files, configuration, and custom messages for
 Livox HAP and Mid-360 class devices.
EOF

install -m 0644 "${BUILD_DIR}/copyright" "${pkg_root}/usr/share/doc/${PACKAGE}/copyright"
printf '%s package\n' "${PACKAGE}" > "${pkg_root}/usr/share/doc/${PACKAGE}/README"
find "${pkg_root}" -type d -exec chmod 0755 {} +
find "${pkg_root}" -type f -exec chmod 0644 {} +
chmod 0755 "${pkg_root}/DEBIAN"
chmod 0755 "${pkg_root}${PREFIX}/lib/${ROS_PACKAGE}/livox_ros_driver2_node"
mkdir -p "${OUTPUT_DIR}"
DEB_TMP="$(mktemp "${OUTPUT_DIR}/.${PACKAGE}.XXXXXXXX")"
fakeroot dpkg-deb --build "${pkg_root}" "${DEB_TMP}" >/dev/null
chmod 0644 "${DEB_TMP}"
deb="${OUTPUT_DIR}/${PACKAGE}_${VERSION}_${ARCH}.deb"
ln -T -- "${DEB_TMP}" "${deb}"
printf '%s\n' "${deb}"
