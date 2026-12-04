import {useEffect, useRef, type ComponentProps, type ReactNode} from 'react';

/**
 * A silent, looping <video> that reliably starts on its own, phones included.
 *
 * `autoPlay` alone is not enough on iOS: Safari only autoplays a video whose
 * `muted` attribute is in the HTML, and React leaves that attribute out of
 * the server-rendered markup (it sets the property after hydration, by which
 * time Safari has already declined to start). So this mutes the element
 * itself and calls play() whenever the video is on screen, which also starts
 * a take that was hidden when the page loaded (the other theme's recording)
 * and pauses one that scrolls away.
 */
export default function AutoplayVideo(props: ComponentProps<'video'>): ReactNode {
  const ref = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    video.muted = true;
    video.defaultMuted = true;
    video.setAttribute('muted', '');
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        // Refused in iOS Low Power Mode; nothing to do about that.
        video.play().catch(() => undefined);
      } else {
        video.pause();
      }
    });
    observer.observe(video);
    return () => observer.disconnect();
  }, []);

  return <video ref={ref} autoPlay loop muted playsInline {...props} />;
}
