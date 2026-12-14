import { Suspense } from "react";
import "./styles/globals.css";
import NavBar, { NavLinks } from "./components/NavBar";

export { metadata } from "@/lib/metadata";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        {/* static pages are prerendered without a query: the same links, nothing carried over */}
        <Suspense fallback={<NavLinks query="" />}>
          <NavBar />
        </Suspense>
        <main>{children}</main>
      </body>
    </html>
  );
}
