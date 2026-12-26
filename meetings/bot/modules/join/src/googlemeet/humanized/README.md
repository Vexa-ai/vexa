# join/src/googlemeet/humanized — humanized X11 input

Human-like pointer/keyboard motion for Google Meet join (evades naive automation
detection). `interactor.ts` (the interactor), `mocap-engine.ts` + `mocap-data.ts`
(recorded motion library → trajectories), `x11-input.ts` (xdotool/X11 driver), `types.ts`,
`index.ts`. Pure logic + X11 calls; the *environment* (Xvfb/xdotool) is provided by the
container, not this brick. `tests/humanized.test.ts` is the L2 check.
