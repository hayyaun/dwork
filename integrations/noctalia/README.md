# Noctalia companion (development)

The `dwork/` directory is the independent plugin package. The local `catalog.toml` is only for the path development source; upstream community catalog generation is separate. See [the plugin's README and IPC contract](dwork/README.md).

Tests run from the Dwork root:

```sh
python -m unittest discover -s tests -p test_noctalia_bridge.py -v
noctalia plugins lint integrations/noctalia/dwork
```
