#!/bin/sh

set -e

echo "Synchronizing 'ecosystem.md'..."

# References

FILE=ecosystem.md

T_KH="../../cpp/kalaheaders/docs"

# Libraries
T_KW="../../cpp/kalawindow/docs"
T_KP="../../cpp/kalaphysics/docs"
T_KL="../../cpp/kalalua/docs"
T_KG="../../cpp/kalagraphics/docs"
T_KC="../../cpp/kalacli/docs"
T_KA="../../cpp/kalaaudio/docs"

#Executables
T_KM="../../cpp/kalamake/docs"
T_EH="../../cpp/elypso-hub/docs"
T_EE="../../cpp/elypso-engine/docs"

for dir in \
    "$T_KH" \
    "$T_KW" \
    "$T_KP" \
    "$T_KL" \
    "$T_KG" \
    "$T_KC" \
    "$T_KA" \
    "$T_KM" \
    "$T_EH" \
    "$T_EE"; do
    cp -f "$FILE" "$dir/"
done

echo "Sync complete!"
