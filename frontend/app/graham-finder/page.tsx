import type { Metadata } from "next";
import GrahamFinder from "./GrahamFinder";

export const metadata: Metadata = { title: "Graham finder · Draupnir" };

export default function GrahamFinderPage() {
  return <GrahamFinder />;
}
