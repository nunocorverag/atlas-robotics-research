"""pytest setup: tests never copy rows to a real durable store, even if local secrets exist."""
import os

os.environ['ATLAS_REMOTE_OFF'] = '1'
