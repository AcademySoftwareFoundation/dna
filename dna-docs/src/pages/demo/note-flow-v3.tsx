import {lazy, type ReactNode} from 'react';
import RecordingPage from '@site/src/components/LiveNoteFlowDemo/RecordingPage';

const NoteFlowV3Demo = lazy(() => import('@site/src/components/LiveNoteFlowV3Demo/NoteFlowV3Demo'));

/**
 * The note flow in the v3 desktop prototype's window, to share or record.
 * Query parameters are RecordingPage's.
 */
export default function NoteFlowV3Page(): ReactNode {
  return (
    <RecordingPage title="DNA note flow (v3 prototype)">
      {(options) => <NoteFlowV3Demo {...options} />}
    </RecordingPage>
  );
}
