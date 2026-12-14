#!/usr/bin/env bash
# Build man, HTML, and GNU info from AsciiDoc sources.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
ver=${PROJECT_VERSION:-$(head -n1 "$root/VERSION" 2>/dev/null | tr -d '\r' || echo 0.0.0)}
ver=${ver#v}
year=${PROJECT_YEAR:-2026}
author=${PROJECT_AUTHOR:-Lenik}
email=${PROJECT_EMAIL:-aclas-tools@bodz.net}
attrs=(-a "project-version=$ver" -a "project-year=$year" -a "project-author=$author" -a "project-email=$email")
outdir=${1:-"$root/build/docs"}
mkdir -p "$outdir"

asciidoctor -b manpage "${attrs[@]}" -o "$outdir/aclas.1" "$root/man/aclas.adoc"
asciidoctor -b html5 "${attrs[@]}" -o "$outdir/guide.html" "$root/docs/guide.adoc"
asciidoctor -b html5 "${attrs[@]}" -o "$root/docs/guide.html" "$root/docs/guide.adoc"

tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT
pandoc -f html -t texinfo -o "$tmpdir/body.texi" "$outdir/guide.html"
{
  printf '%s\n' '\input texinfo' '@setfilename aclas.info' '@settitle aclas-tools User Guide' '@documentencoding UTF-8' ''
  cat "$tmpdir/body.texi"
  printf '\n@bye\n'
} > "$tmpdir/aclas.texi"
makeinfo --no-split -o "$outdir/aclas.info" "$tmpdir/aclas.texi"
cp -f "$outdir/aclas.info" "$root/docs/aclas.info"
printf 'Built: %s/aclas.1 %s/guide.html %s/aclas.info\n' "$outdir" "$outdir" "$outdir"
