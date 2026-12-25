- **Desktop: a transcriber that cannot start no longer stops the desktop.** When the Zoom, Teams or YouTube transcriber
  could not be made (for example its model did not load), the desktop process ended and every transcript it held in
  memory was lost. Now only that connection ends, and a `health` frame of kind `transcriber-start` says why.
