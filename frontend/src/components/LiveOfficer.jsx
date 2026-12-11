import { useEffect, useRef, useSyncExternalStore } from 'react';
import Avatar from './Avatar';
import { subscribe, videoTrack } from '../avatar/liveOfficer';

// The live video officer when she's connected, else the SVG avatar with the same props.
export default function LiveOfficer(props) {
  const track = useSyncExternalStore(subscribe, videoTrack);
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!track || !el) return undefined;
    track.attach(el);
    return () => { track.detach(el); };
  }, [track]);
  if (!track) return <Avatar {...props} />;
  return <div className="avatar officer-video" aria-hidden="true"><video ref={ref} autoPlay playsInline muted /></div>;
}
