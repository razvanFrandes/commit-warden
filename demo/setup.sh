#!/bin/sh
# Builds the throwaway repository the demo GIF is recorded in.
# Usage: demo/setup.sh /tmp/warden-demo   (then run `vhs demo/demo.tape` from the repo root)
set -e
D="${1:-/tmp/warden-demo}"
rm -rf "$D" && mkdir -p "$D/shop/tests" "$D/home"
cd "$D/shop"
git init -q -b main
git config user.email demo@example.com
git config user.name demo
cat > cart.py <<'EOF'
def total(items):
    return sum(price * qty for price, qty in items)
EOF
cat > tests/test_cart.py <<'EOF'
from cart import total


def test_total():
    assert total([(10, 2), (5, 1)]) == 25


def test_empty_cart():
    assert total([]) == 0
EOF
git add -A && git commit -q -m "cart with tests"
WARDEN_HOME="$D/home" commit-warden install >/dev/null
# what the agent did: it could not make test_total pass, so it removed the assertion
cat > tests/test_cart.py <<'EOF'
from cart import total


def test_total():
    pass


def test_empty_cart():
    assert total([]) == 0
EOF
git add -A
