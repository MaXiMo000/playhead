import { useMemo, useState } from "react";
import { diffWordsWithSpace } from "diff";
import "./DiffTheater.css";

interface Props {
  before: string | null;
  after: string | null;
  // Changing this remounts the animation -- the caller passes the active
  // event's tool_use_id so scrubbing to a different event replays the
  // morph from scratch instead of leaving stale animation state behind.
  eventKey: string;
}

// Not a static red/green diff table: insertions and deletions animate in,
// staggered by chunk, so the edit reads as something that happened.
// diffWordsWithSpace rather than diffChars: character-level diffing on code
// produces single-letter fragments; word-level chunks are what a reader
// perceives as "the part that changed."
export default function DiffTheater({ before, after, eventKey }: Props) {
  const [replayNonce, setReplayNonce] = useState(0);

  const parts = useMemo(
    () => diffWordsWithSpace(before ?? "", after ?? ""),
    [before, after],
  );

  return (
    <div className="diff-theater-frame">
      <div className="diff-theater-controls">
        <span className="eyebrow">Diff theater</span>
        <button onClick={() => setReplayNonce((n) => n + 1)}>↻ Replay</button>
      </div>
      {before === null && after === null ? (
        <p className="diff-theater-empty">
          File contents were not recorded. They are opt-in: set PLAYHEAD_RECORD_CONTENT=1 before a
          session to replay its diffs.
        </p>
      ) : (
        <div className="diff-theater" key={`${eventKey}-${replayNonce}`}>
          {parts.map((part, i) => (
            <span
              key={i}
              className={part.added ? "diff-added" : part.removed ? "diff-removed" : "diff-same"}
              style={part.added || part.removed ? { animationDelay: `${i * 35}ms` } : undefined}
            >
              {part.value}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
