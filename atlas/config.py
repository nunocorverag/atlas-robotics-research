"""Read Atlas configuration from the project TOML file."""
import tomllib
from .store import ROOT

def load():
    with (ROOT/'atlas.toml').open('rb') as file:
        return tomllib.load(file)
