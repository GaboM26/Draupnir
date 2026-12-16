import type { Metadata } from "next";
import { RELEASES } from "@/lib/releases";
import ReleaseNotes from "../components/ReleaseNotes";

export const metadata: Metadata = { title: "Release notes · Draupnir" };

export default function Releases() {
  return (
    <>
      <h1>Release notes</h1>
      {RELEASES.map((release) => (
        <ReleaseNotes key={release.title} release={release} />
      ))}
    </>
  );
}
