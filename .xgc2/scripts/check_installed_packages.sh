#!/usr/bin/env bash
set -euo pipefail

INSTALL_ROOT="${1:-}"
set +u
source /opt/ros/noetic/setup.bash
set -u
if [[ -n "${INSTALL_ROOT}" ]]; then
  export ROS_PACKAGE_PATH="${INSTALL_ROOT}/opt/ros/noetic/share:${ROS_PACKAGE_PATH:-}"
fi

test "$(rospack find livox_ros_driver2)" = "${INSTALL_ROOT}/opt/ros/noetic/share/livox_ros_driver2"
test -x "${INSTALL_ROOT}"/opt/ros/noetic/lib/livox_ros_driver2/livox_ros_driver2_node
test -f "${INSTALL_ROOT}"/opt/ros/noetic/include/livox_ros_driver2/CustomMsg.h
test -f "${INSTALL_ROOT}"/opt/ros/noetic/share/livox_ros_driver2/launch_ROS1/msg_MID360.launch
test -f "${INSTALL_ROOT}"/opt/ros/noetic/share/livox_ros_driver2/config/MID360_config.json

notice="${INSTALL_ROOT}/usr/share/doc/ros-noetic-livox-ros-driver2/copyright"
test -s "$notice"
grep -Eq "^SDK-Commit: [0-9a-f]{40}$" "$notice"
grep -Eq "^SDK-Archive-SHA256: [0-9a-f]{64}$" "$notice"

echo "Installed package check passed"
