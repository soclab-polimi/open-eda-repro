#!/bin/bash
# Build recipes for standalone EDA tools. Pinned versions live in configs/versions.yaml;
# use `uv run eda-repro install-tools` rather than calling this script directly.
#
# Usage:
#   install_tools.sh prereqs
#   install_tools.sh build <tool> <repo-url> <commit> <install-prefix>
#
# <commit> must be a full 40-char SHA: moving refs (branches, tags) are rejected.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${ROOT_DIR}/tools/src"
BUILD_DIR="${ROOT_DIR}/tools/build"
NPROC="$(getconf _NPROCESSORS_ONLN)"

OS="$(uname -s)"
PKG_MANAGER=""

if [ "${OS}" = "Linux" ] && command -v apt-get >/dev/null 2>&1; then
  PKG_MANAGER="apt"
elif [ "${OS}" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
  PKG_MANAGER="brew"
fi

usage() {
  sed -n '5,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit 1
}

require_cmd() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: required command not found: $cmd"
    exit 1
  fi
}

install_prerequisites() {
  echo "Installing build prerequisites..."

  if [ "${PKG_MANAGER}" = "apt" ]; then
    sudo apt-get update
    sudo apt-get install -y \
      build-essential \
      clang \
      bison \
      flex \
      libreadline-dev \
      gawk \
      tcl-dev \
      libffi-dev \
      git \
      graphviz \
      xdot \
      pkg-config \
      python3 \
      python3-dev \
      python3-pip \
      cmake \
      ninja-build \
      libboost-system-dev \
      libboost-python-dev \
      libboost-filesystem-dev \
      zlib1g-dev \
      libeigen3-dev \
      qtbase5-dev \
      qttools5-dev \
      qttools5-dev-tools \
      libqt5xmlpatterns5-dev \
      libgl1-mesa-dev \
      libx11-dev \
      libxext-dev \
      libxrender-dev \
      libxft-dev \
      libxpm-dev \
      tk-dev \
      m4 \
      autoconf \
      automake \
      libtool \
      ccache
    return
  fi

  if [ "${PKG_MANAGER}" = "brew" ]; then
    brew update
    brew install \
      autoconf \
      automake \
      bison \
      boost \
      ccache \
      cmake \
      eigen \
      flex \
      git \
      libffi \
      libtool \
      m4 \
      ninja \
      pkg-config \
      python \
      qt \
      readline \
      tcl-tk
    return
  fi

  echo "Warning: no supported package manager found for automatic prerequisites install."
  echo "Install compiler toolchain and build dependencies manually, then rerun this script."
}

# Check out exactly <commit> (with submodules) in tools/src/<tool>.
checkout_commit() {
  local name="$1"
  local url="$2"
  local commit="$3"
  local dir="${SRC_DIR}/${name}"

  if [ ! -d "${dir}/.git" ]; then
    git clone "${url}" "${dir}"
  fi

  git -C "${dir}" fetch origin "${commit}"
  git -C "${dir}" -c advice.detachedHead=false checkout --detach "${commit}"
  git -C "${dir}" submodule update --init --recursive

  local head
  head="$(git -C "${dir}" rev-parse HEAD)"
  if [ "${head}" != "${commit}" ]; then
    echo "Error: ${name} is at ${head}, expected ${commit}"
    exit 1
  fi
}

build_yosys() {
  make -C "$1" -j"${NPROC}"
  make -C "$1" install PREFIX="$2"
}

# OpenROAD and OpenSTA need CMake >= 3.21 (policy CMP0144).
check_cmake_version() {
  require_cmd cmake
  local required="3.21"
  local found
  found="$(cmake --version | head -n 1 | awk '{print $3}')"
  if [ "$(printf '%s\n' "${required}" "${found}" | sort -V | head -n 1)" != "${required}" ]; then
    echo "Error: CMake ${required} or newer is required (found: ${found})"
    exit 1
  fi
}

build_cmake() {
  check_cmake_version
  cmake -S "$1" -B "$3" -DCMAKE_INSTALL_PREFIX="$2"
  cmake --build "$3" -j"${NPROC}"
  cmake --install "$3"
}

build_autotools() {
  (
    cd "$1"
    [ -x ./configure ] || ./autogen.sh  # e.g. SWIG: configure is generated
    ./configure --prefix="$2"
    make -j"${NPROC}"
    make install
  )
}

# OpenROAD's own scripts install its dependencies (OR-Tools, Boost, ...) and set the CMake
# package roots. SWIG_EXECUTABLE points to the pinned SWIG (set by `eda-repro install-tools`).
build_openroad() {
  check_cmake_version
  (
    cd "$1"
    if [ -x ./etc/DependencyInstaller.sh ]; then
      if [ "${OS}" = "Linux" ]; then
        sudo ./etc/DependencyInstaller.sh -all
      else
        ./etc/DependencyInstaller.sh -all
      fi
    fi
    local cmake_args=""
    [ -n "${SWIG_EXECUTABLE:-}" ] && cmake_args="-DSWIG_EXECUTABLE=${SWIG_EXECUTABLE}"
    ./etc/Build.sh -dir="$3" -prefix="$2" -cmake="${cmake_args}"
  )
}

build_klayout() {
  (
    cd "$1"
    ./build.sh -prefix "$2"
  )
}

build_tool() {
  local name="$1"
  local url="$2"
  local commit="$3"
  local prefix="$4"
  local src="${SRC_DIR}/${name}"
  local build="${BUILD_DIR}/${name}/${commit:0:12}"

  if ! [[ "${commit}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "Error: commit must be a full 40-char SHA, got '${commit}'"
    exit 1
  fi

  require_cmd git
  require_cmd make

  mkdir -p "${SRC_DIR}" "${BUILD_DIR}" "${prefix}"
  checkout_commit "${name}" "${url}" "${commit}"

  case "${name}" in
    yosys) build_yosys "${src}" "${prefix}" ;;
    openroad) build_openroad "${src}" "${prefix}" "${build}" ;;
    opensta) build_cmake "${src}" "${prefix}" "${build}" ;;
    magic | netgen | swig) build_autotools "${src}" "${prefix}" ;;
    klayout) build_klayout "${src}" "${prefix}" ;;
    *)
      echo "Error: no build recipe for tool '${name}'"
      exit 1
      ;;
  esac

  # Some upstream Makefiles (magic, netgen) exit 0 even when a sub-make fails.
  local binary="${name}"
  [ "${name}" = "opensta" ] && binary="sta"
  if [ ! -x "${prefix}/bin/${binary}" ]; then
    echo "Error: build reported success but ${prefix}/bin/${binary} is missing"
    exit 1
  fi

  echo "Installed ${name} @ ${commit} into ${prefix}"
}

case "${1:-}" in
  prereqs)
    install_prerequisites
    ;;
  build)
    [ $# -eq 5 ] || usage
    build_tool "$2" "$3" "$4" "$5"
    ;;
  *)
    usage
    ;;
esac
