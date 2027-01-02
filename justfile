bd: build
    ./bin/bd

build:
    blood pkg fetch
    blood check
    blood lint
    bash scripts/build-bd.sh

install: build
    mkdir -p "$HOME/.local/bin"
    install -m 755 bin/bd "$HOME/.local/bin/bd"
