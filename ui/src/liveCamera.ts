import { ref } from 'vue';
import { request } from './bridge';

export function useLiveCamera() {
  const video = ref<HTMLVideoElement>();
  const active = ref(false);
  const playing = ref(false);
  const error = ref('');
  let session: RTCPeerConnection | undefined;
  let watchdog: ReturnType<typeof setTimeout>;
  let frameId: number | undefined;
  let finishGathering: (() => void) | undefined;

  function stop(reason = '') {
    const peer = session;
    session = undefined;
    finishGathering?.();
    clearTimeout(watchdog);
    peer?.close();
    if (video.value) {
      if (frameId !== undefined) video.value.cancelVideoFrameCallback(frameId);
      video.value.ontimeupdate = null;
      video.value.srcObject = null;
    }
    frameId = undefined;
    active.value = false;
    playing.value = false;
    error.value = reason;
  }

  async function start(device: string) {
    if (active.value || document.hidden) return;
    if (typeof RTCPeerConnection !== 'function' || !video.value) return stop('liveUnsupported');
    const screen = video.value;
    let peer: RTCPeerConnection;
    try {
      peer = new RTCPeerConnection({ iceServers: [] });
    } catch { return stop('liveUnsupported'); }
    session = peer;
    const current = () => peer === session;
    active.value = true;
    error.value = '';
    function deadline() {
      clearTimeout(watchdog);
      watchdog = setTimeout(() => { if (current()) stop('liveNoFrames'); }, 15_000);
    }
    deadline();
    peer.onconnectionstatechange = () => {
      if (current() && ['disconnected', 'failed', 'closed'].includes(peer.connectionState)) stop('liveUnavailable');
    };
    peer.ontrack = ({ track }) => {
      if (!current() || track.kind !== 'video') return;
      track.onended = () => { if (current()) stop('liveUnavailable'); };
      screen.srcObject = new MediaStream([track]);
      const frame = () => {
        if (!current()) return;
        playing.value = true;
        deadline();
      };
      if (typeof screen.requestVideoFrameCallback === 'function') {
        // A live stream's playback clock can advance even when the picture freezes.
        const received = () => {
          if (!current()) return;
          frame();
          frameId = screen.requestVideoFrameCallback(received);
        };
        frameId = screen.requestVideoFrameCallback(received);
      } else {
        let lastTime = -1;
        screen.ontimeupdate = () => {
          if (screen.videoWidth && screen.readyState >= 2 && screen.currentTime > lastTime) {
            lastTime = screen.currentTime;
            frame();
          }
        };
      }
      void screen.play().catch(() => { if (current()) stop('liveNoFrames'); });
    };
    try {
      peer.addTransceiver('video', { direction: 'recvonly' });
      const offer = await peer.createOffer();
      if (!current()) return;
      await peer.setLocalDescription(offer);
      if (!current()) return;
      if (peer.iceGatheringState !== 'complete') {
        // The firmware accepts one offer, without trickle signaling.
        await new Promise<void>(resolve => {
          const done = () => {
            clearTimeout(timer);
            finishGathering = undefined;
            peer.onicegatheringstatechange = null;
            resolve();
          };
          const timer = setTimeout(done, 2000);
          finishGathering = done;
          peer.onicegatheringstatechange = () => { if (peer.iceGatheringState === 'complete') done(); };
        });
      }
      if (!current()) return;
      const sdp = peer.localDescription?.sdp;
      if (!sdp) return stop('liveUnsupported');
      const answer = await request<RTCSessionDescriptionInit>('live', { device, sdp, retry: true });
      if (current()) await peer.setRemoteDescription(answer);
    } catch (cause) {
      if (!current()) return;
      const code = cause instanceof Error ? cause.message : '';
      stop(['permission', 'busy', 'timeout', 'target_changed', 'liveInvalid'].includes(code) ? code : 'liveUnavailable');
    }
  }
  return { video, active, playing, error, start, stop };
}
