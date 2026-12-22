# Separate env for intraday market data (kept apart from ../env.nix so the daily collector's env is untouched).
#   nix-build intraday/env.nix -o intraday/.env
{ pkgs ? import <nixpkgs> { } }:

pkgs.python3.withPackages (p: with p; [ yfinance pandas ])
