# Python environment for the collector and analysis.
# Build once (creates ./.pyenv, which is also a GC root so it survives nix-collect-garbage):
#   nix-build env.nix -o .pyenv
{ pkgs ? import <nixpkgs> { } }:

pkgs.python3.withPackages (p: with p; [
  beautifulsoup4
  lxml
  pandas
  matplotlib
  statsmodels
  pdfplumber
])
