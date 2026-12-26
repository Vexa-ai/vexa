"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, Mic, MicOff, Video, VideoOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { Devices } from "@/hooks/use-call";
import type { CallNotice } from "@/lib/call/doors";
import { Notice } from "./notice";

export interface LobbyChoice {
  name: string;
  transcribe: boolean;
  devices: Devices;
}

const NAME_KEY = "vexa-call-name";

/** Before joining: the notice, the name, and a look at your own camera. Nothing is sent anywhere until Join. */
export function Lobby({ starting, notice, name: known, onJoin }: {
  starting: boolean;
  notice: CallNotice;
  name: string;
  onJoin: (choice: LobbyChoice) => Promise<void>;
}) {
  const [name, setName] = useState(() => known || window.localStorage.getItem(NAME_KEY) || "");
  const [transcribe, setTranscribe] = useState(true);
  const [microphone, setMicrophone] = useState(true);
  const [camera, setCamera] = useState(false);
  const [chosen, setChosen] = useState<{ microphoneId?: string; cameraId?: string }>({});
  const [joining, setJoining] = useState(false);
  const [trouble, setTrouble] = useState<string | null>(null);
  const preview = useOwnCamera(camera, chosen.cameraId, (why) => {
    setCamera(false);
    setTrouble(why);
  });
  const devices = useDevices(camera);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setJoining(true);
    setTrouble(null);
    window.localStorage.setItem(NAME_KEY, name.trim());
    try {
      await onJoin({ name, transcribe, devices: { microphone, camera, ...chosen } });
    } catch (error) {
      setTrouble(error instanceof Error ? error.message : "Something went wrong. Try again.");
      setJoining(false);
    }
  };

  return (
    <form onSubmit={submit} className="w-full max-w-md space-y-4">
      <div className="relative aspect-video overflow-hidden rounded-xl bg-muted">
        {camera ? (
          <video ref={preview} autoPlay playsInline muted className="size-full object-cover -scale-x-100" />
        ) : (
          <p className="flex size-full items-center justify-center text-sm text-muted-foreground">Your camera is off</p>
        )}
        <div className="absolute inset-x-0 bottom-3 flex justify-center gap-2">
          <Button type="button" size="icon-lg" variant={microphone ? "secondary" : "destructive"}
            aria-label={microphone ? "Join with the microphone off" : "Join with the microphone on"}
            onClick={() => setMicrophone(!microphone)}>
            {microphone ? <Mic /> : <MicOff />}
          </Button>
          <Button type="button" size="icon-lg" variant={camera ? "secondary" : "destructive"}
            aria-label={camera ? "Turn the camera off" : "Turn the camera on"} onClick={() => setCamera(!camera)}>
            {camera ? <Video /> : <VideoOff />}
          </Button>
        </div>
      </div>
      <DevicePicker label="Microphone" devices={devices.audioinput} value={chosen.microphoneId}
        onPick={(microphoneId) => setChosen({ ...chosen, microphoneId })} />
      <DevicePicker label="Camera" devices={devices.videoinput} value={chosen.cameraId}
        onPick={(cameraId) => setChosen({ ...chosen, cameraId })} />
      <div className="space-y-1.5">
        <Label htmlFor="call-name">Your name</Label>
        <Input id="call-name" value={name} onChange={(event) => setName(event.target.value)} maxLength={80} required
          autoComplete="name" placeholder="How others see you" />
      </div>
      <Notice notice={notice} transcribe={transcribe} onTranscribe={setTranscribe} />
      {trouble && <p role="alert" className="text-sm text-destructive">{trouble}</p>}
      <Button type="submit" size="lg" className="w-full" disabled={joining || !name.trim()}>
        {joining && <Loader2 className="animate-spin" />}
        {starting ? "Start the call" : "Join the call"}
      </Button>
    </form>
  );
}

/** Your own camera in the picture above, opened only while it is on. */
function useOwnCamera(on: boolean, deviceId: string | undefined, onTrouble: (why: string) => void) {
  const element = useRef<HTMLVideoElement>(null);
  const tell = useRef(onTrouble);
  useEffect(() => {
    tell.current = onTrouble;
  });
  useEffect(() => {
    if (!on) return;
    let stream: MediaStream | null = null;
    let wanted = true;
    const stop = () => stream?.getTracks().forEach((track) => track.stop());
    if (!navigator.mediaDevices) {
      tell.current("Cameras and microphones need a secure (https) address.");
      return;
    }
    navigator.mediaDevices
      .getUserMedia({ video: deviceId ? { deviceId: { exact: deviceId } } : true })
      .then((opened) => {
        stream = opened;
        if (!wanted) stop();
        else if (element.current) element.current.srcObject = opened;
      })
      .catch(() => wanted && tell.current("The camera did not open. Allow it in the address bar, or join without it."));
    return () => {
      wanted = false;
      stop();
    };
  }, [on, deviceId]);
  return element;
}

/** The devices the browser names. It names none until the person has allowed one. */
function useDevices(again: unknown) {
  const [found, setFound] = useState<MediaDeviceInfo[]>([]);
  useEffect(() => {
    const media = navigator.mediaDevices;
    if (!media) return;
    const read = () => void media.enumerateDevices().then(setFound).catch(() => {});
    read();
    media.addEventListener("devicechange", read);
    return () => media.removeEventListener("devicechange", read);
  }, [again]);
  const named = (kind: MediaDeviceKind) => found.filter((device) => device.kind === kind && device.deviceId && device.label);
  return { audioinput: named("audioinput"), videoinput: named("videoinput") };
}

function DevicePicker({ label, devices, value, onPick }: {
  label: string;
  devices: MediaDeviceInfo[];
  value: string | undefined;
  onPick: (id: string) => void;
}) {
  if (devices.length < 2) return null;
  return (
    <label className="flex items-center gap-3 text-sm">
      <span className="w-24 shrink-0 text-muted-foreground">{label}</span>
      <select className="min-w-0 flex-1 rounded-md border bg-background px-2 py-1.5" value={value ?? devices[0].deviceId}
        onChange={(event) => onPick(event.target.value)}>
        {devices.map((device) => <option key={device.deviceId} value={device.deviceId}>{device.label}</option>)}
      </select>
    </label>
  );
}
