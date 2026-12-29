# Livox SDK source for the Noetic Debian build

`./.xgc2/sdk-input.json` records the reviewed Livox-SDK2 repository, exact
commit, uncompressed Git tar SHA-256, and the notice paths and header blocks
used by the static link. The driver and relevant vendor texts are kept in the
installed package's `copyright`, even where other documentation is excluded.

Normal CI obtains that commit from its existing official upstream and checks
its archive before running Docker. It never resolves an SDK branch or tag.
The build container is disconnected; SDK demos and SDK shared libraries are
not built as part of this ROS1 package. ROS2 uses a separate build path.

For an offline build, supply the reviewed plain `git archive --format=tar`
without a path prefix and the full ID of an existing Focal Noetic image:

```sh
.xgc2/scripts/build_debs_in_docker.sh --offline --image "$LOCAL_IMAGE_ID" \
  --sdk-archive "$REVIEWED_SDK_TAR" --output-dir "$OUTPUT_DIRECTORY"
```

Offline mode never fetches SDK source or pulls an image. Build work is in a
bounded temporary filesystem, not the checkout. The package script requires
the matching archive and the build stamp that binds it to the staged node;
it does not accept a freestanding license file or a previously packaged node.
