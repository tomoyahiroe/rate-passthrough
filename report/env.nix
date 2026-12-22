# Renderer for the MyST report (separate from ../env.nix so the daily collector's env is untouched).
#   nix-build report/env.nix -o report/.env
# Japanese font for the figures:
#   nix-build "<nixpkgs>" -A ipaexfont -o report/.font
{ pkgs ? import <nixpkgs> { } }:

pkgs.python3.withPackages (p: with p; [
  sphinx
  myst-parser
  sphinx-book-theme
])
