# Teachless AI Robot

Local workspace for adapting robot programs to part variants.

On Apple Silicon, start the Podman machine and install Node.js and uv. Supply the project's configuration in the root `.env`. Then run:

```sh
./scripts/setup
./scripts/demo
```

Setup installs the locked dependencies, builds the arm64 CAD image and checks the configured model and embeddings. The demo opens the web workspace on port 5173. Press Ctrl-C to stop the processes started by the launcher.

```sh
uv run pytest -q
npm run build --workspace @teachless/web
npm run test:e2e
```
