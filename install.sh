#!/bin/bash

set -e

APP_NAME="mpvcenter"
SOURCE_FILE="mpvcenter.py"
TARGET_FILE="/usr/local/bin/mpvcenter"

echo "Instalando $APP_NAME..."

if [ ! -f "$SOURCE_FILE" ]; then
    echo "Error: no se encontró $SOURCE_FILE en la carpeta actual."
    exit 1
fi

chmod +x "$SOURCE_FILE"
sudo cp "$SOURCE_FILE" "$TARGET_FILE"
sudo chmod +x "$TARGET_FILE"

echo
echo "Instalación completada."
echo "Ahora podés ejecutar:"
echo "  mpvcenter"
