- **Lite: `make probe SURFACE=lite` runs on a default install.** It took the admin key only from the shell, so
  with none there it could not make its probe user. It now uses the running container's own key when the shell
  gives none, and passes either key to `curl` on its standard input, never on a command line.
