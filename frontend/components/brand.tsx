import Link from "next/link";
import Image from "next/image";

export function Brand() {
  return (
    <Link href="/" className="brand" aria-label="DataForge-AI dashboard">
      <Image
        src="/images/dataforge-logo.png"
        alt=""
        width={1254}
        height={1254}
        className="brand-icon"
        priority
      />
      <span className="brand-wordmark">
        <Image
          src="/images/dataforge-wordmark-transparent.png"
          alt="DataForge AI"
          width={2170}
          height={725}
          priority
        />
      </span>
    </Link>
  );
}
