import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "SnapSort Reviews",
  description: "Review the SnapSort website and download experience.",
  icons: {
    icon: "/favicon.svg",
    shortcut: "/favicon.svg",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
