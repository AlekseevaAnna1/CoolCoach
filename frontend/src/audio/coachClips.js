import { createVideoPlayer } from 'expo-video';

let viewListener = null;
let publishedPlayer = null;

export function bindCoachPlayer(listener) {
  viewListener = listener;
  listener(publishedPlayer);
  return () => {
    if (viewListener === listener) {
      viewListener = null;
    }
  };
}

function publish(player) {
  publishedPlayer = player;
  viewListener?.(player);
}

function clipUri(base64, audioId) {
  const { File, Paths } = require('expo-file-system');
  const safe = String(audioId).replace(/[^a-zA-Z0-9_-]/g, '') || 'clip';
  const file = new File(Paths.cache, `coach-${safe}.mp3`);
  file.create({ overwrite: true, intermediates: true });
  file.writeSync(base64, { encoding: 'base64' });
  return file.uri;
}

export function createClipPlayer(onAck) {
  let player = null;
  let activeId = null;
  let activeKind = null;
  let ackedPlaying = false;
  let onSummaryStart = null;

  function ack(audioId, state) {
    if (audioId) {
      onAck(audioId, state);
    }
  }

  function attach(next) {
    next.loop = false;
    next.audioMixingMode = 'doNotMix';
    next.addListener('playingChange', ({ isPlaying }) => {
      if (!isPlaying || !activeId || ackedPlaying) {
        return;
      }
      ackedPlaying = true;
      const audioId = activeId;
      const kind = activeKind;
      ack(audioId, 'playing');
      if (kind === 'summary') {
        onSummaryStart?.();
      }
    });
    next.addListener('playToEnd', () => {
      if (!activeId || !ackedPlaying) {
        return;
      }
      const audioId = activeId;
      activeId = null;
      ack(audioId, 'ended');
    });
    next.addListener('statusChange', ({ status }) => {
      if (status !== 'error' || !activeId) {
        return;
      }
      const audioId = activeId;
      activeId = null;
      ack(audioId, 'error');
    });
  }

  return {
    async offer(event, summaryStarted) {
      const audioId = event?.audio_id;
      const base64 = event?.audio_base64;
      if (!audioId || typeof base64 !== 'string' || !base64) {
        return;
      }
      onSummaryStart = summaryStarted;
      activeId = audioId;
      activeKind = event.kind;
      ackedPlaying = false;

      let uri;
      try {
        uri = clipUri(base64, audioId);
      } catch {
        uri = `data:audio/mpeg;base64,${base64}`;
      }

      try {
        if (!player) {
          player = createVideoPlayer({ uri });
          attach(player);
          publish(player);
        } else {
          await player.replaceAsync({ uri });
        }
        if (activeId !== audioId) {
          return;
        }
        player.play();
      } catch {
        if (activeId === audioId) {
          activeId = null;
          ack(audioId, 'error');
        }
      }
    },

    cancel(audioId) {
      if (!audioId || activeId !== audioId) {
        return;
      }
      activeId = null;
      try {
        player?.pause();
      } catch {
        // Клип уже остановлен вместе с плеером.
      }
    },

    close() {
      activeId = null;
      onSummaryStart = null;
      const current = player;
      player = null;
      publish(null);
      if (!current) {
        return;
      }
      setTimeout(() => {
        try {
          current.pause();
          current.release();
        } catch {
          // Плеер уже освобождён экраном.
        }
      }, 0);
    },
  };
}
