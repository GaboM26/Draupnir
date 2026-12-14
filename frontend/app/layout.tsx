import { Suspense } from "react";
import "./styles/globals.css";
import NavBar from "./components/NavBar";

export { metadata } from "@/lib/metadata";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        <Suspense>
          <NavBar />
        </Suspense>
        <main>{children}</main>
      </body>
    </html>
  );
}
