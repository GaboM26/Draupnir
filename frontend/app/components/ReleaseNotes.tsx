import { longDate } from "@/lib/format";
import type { Release } from "@/lib/releases";

export default function ReleaseNotes({ release }: { release: Release }) {
  return (
    <article className="release">
      <h3>{release.title}</h3>
      <p className="muted">
        <time dateTime={release.date}>{longDate(release.date)}</time>
      </p>
      <ul>
        {release.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </article>
  );
}
