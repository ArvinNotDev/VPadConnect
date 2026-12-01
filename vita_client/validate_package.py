#!/usr/bin/env python3
"""Validate Vita LiveArea PNGs and the VPK created by the VitaSDK toolchain."""

from __future__ import annotations

import argparse
import binascii
import struct
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

EXPECTED_IMAGES = {
    "sce_sys/icon0.png": (128, 128),
    "sce_sys/pic0.png": (960, 544),
    "sce_sys/livearea/contents/bg.png": (840, 500),
    "sce_sys/livearea/contents/startup.png": (280, 158),
    "sce_sys/livearea/contents/logo0.png": (438, 181),
    "sce_sys/livearea/contents/logo1.png": (200, 62),
}
REQUIRED_VPK_FILES = {
    "eboot.bin",
    "sce_sys/param.sfo",
    "sce_sys/livearea/contents/template.xml",
    *EXPECTED_IMAGES,
}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_IMAGE_BYTES = 1024 * 1024  # Project budget, not a claimed Sony limit.
MAX_TOTAL_IMAGE_BYTES = 4 * 1024 * 1024


class ValidationError(Exception):
    """Raised when an asset or package violates the expected Vita format."""


def inspect_png(data: bytes, name: str) -> tuple[int, int]:
    if len(data) > MAX_IMAGE_BYTES:
        raise ValidationError(f"{name}: exceeds the 1 MiB project budget")
    if not data.startswith(PNG_SIGNATURE):
        raise ValidationError(f"{name}: invalid PNG signature")

    offset = len(PNG_SIGNATURE)
    width = height = bit_depth = color_type = None
    palette_entries = 0
    has_alpha = has_idat = has_iend = False

    while offset < len(data):
        if offset + 12 > len(data):
            raise ValidationError(f"{name}: truncated PNG chunk")

        length = struct.unpack_from(">I", data, offset)[0]
        chunk_type = data[offset + 4 : offset + 8]
        chunk_end = offset + length + 12
        if chunk_end > len(data):
            raise ValidationError(f"{name}: truncated {chunk_type!r} chunk")

        chunk_data = data[offset + 8 : offset + 8 + length]
        expected_crc = struct.unpack_from(">I", data, offset + 8 + length)[0]
        actual_crc = binascii.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ValidationError(f"{name}: CRC mismatch in {chunk_type!r}")

        if width is None and chunk_type != b"IHDR":
            raise ValidationError(f"{name}: IHDR is not the first PNG chunk")

        if chunk_type == b"IHDR":
            if width is not None or length != 13:
                raise ValidationError(f"{name}: malformed or duplicate IHDR")
            (
                width,
                height,
                bit_depth,
                color_type,
                compression,
                filtering,
                interlace,
            ) = struct.unpack(">IIBBBBB", chunk_data)
            if (compression, filtering, interlace) != (0, 0, 0):
                raise ValidationError(f"{name}: unsupported PNG compression/filter/interlace")

        elif chunk_type == b"PLTE":
            if has_idat or length != 768:
                raise ValidationError(f"{name}: expected a 256-entry palette before IDAT")
            palette_entries = length // 3

        elif chunk_type == b"tRNS":
            has_alpha = True

        elif chunk_type == b"IDAT":
            if palette_entries != 256:
                raise ValidationError(f"{name}: 256-entry PLTE must precede IDAT")
            has_idat = True

        elif chunk_type == b"IEND":
            if length != 0:
                raise ValidationError(f"{name}: malformed IEND")
            has_iend = True
            offset = chunk_end
            break

        offset = chunk_end

    if offset != len(data) or not has_iend or not has_idat:
        raise ValidationError(f"{name}: incomplete PNG or trailing bytes")
    if bit_depth != 8 or color_type != 3 or palette_entries != 256:
        raise ValidationError(
            f"{name}: require 8-bit indexed PNG with 256 palette entries; "
            f"got depth={bit_depth}, type={color_type}, entries={palette_entries}"
        )
    if has_alpha:
        raise ValidationError(f"{name}: palette transparency is unsupported; flatten alpha")

    return width, height


def validate_assets(vita_client_dir: Path) -> list[str]:
    total_size = 0
    report = []

    for relative_path, expected_dimensions in EXPECTED_IMAGES.items():
        path = vita_client_dir / relative_path
        if not path.is_file():
            raise ValidationError(f"missing required asset: {path}")

        data = path.read_bytes()
        total_size += len(data)
        dimensions = inspect_png(data, relative_path)
        if dimensions != expected_dimensions:
            raise ValidationError(
                f"{relative_path}: expected {expected_dimensions[0]}x{expected_dimensions[1]}, "
                f"got {dimensions[0]}x{dimensions[1]}"
            )

        report.append(
            f"{relative_path}: {dimensions[0]}x{dimensions[1]}, "
            f"8-bit indexed/256 colors, {len(data)} bytes"
        )

    if total_size > MAX_TOTAL_IMAGE_BYTES:
        raise ValidationError(
            f"PNG assets total {total_size} bytes exceeds the 4 MiB project budget"
        )

    template = vita_client_dir / "sce_sys/livearea/contents/template.xml"
    if not template.is_file():
        raise ValidationError(f"missing LiveArea template: {template}")
    try:
        ElementTree.parse(template)
    except ElementTree.ParseError as error:
        raise ValidationError(f"invalid LiveArea template XML: {error}") from error

    return report


def validate_vpk(path: Path) -> list[str]:
    if not path.is_file() or path.stat().st_size == 0:
        raise ValidationError(f"VPK is missing or empty: {path}")

    try:
        with zipfile.ZipFile(path) as archive:
            bad_entry = archive.testzip()
            if bad_entry:
                raise ValidationError(f"VPK CRC check failed: {bad_entry}")

            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValidationError("VPK contains duplicate archive paths")
            missing = REQUIRED_VPK_FILES.difference(names)
            if missing:
                raise ValidationError(
                    "VPK is missing required files: " + ", ".join(sorted(missing))
                )

            for name, expected_dimensions in EXPECTED_IMAGES.items():
                dimensions = inspect_png(archive.read(name), name)
                if dimensions != expected_dimensions:
                    raise ValidationError(
                        f"VPK {name}: expected {expected_dimensions}, got {dimensions}"
                    )

            template = archive.read("sce_sys/livearea/contents/template.xml")
            try:
                ElementTree.fromstring(template)
            except ElementTree.ParseError as error:
                raise ValidationError(f"VPK has invalid LiveArea XML: {error}") from error

            eboot = archive.read("eboot.bin")
            param_sfo = archive.read("sce_sys/param.sfo")
            if not eboot or not param_sfo.startswith(b"\x00PSF"):
                raise ValidationError("VPK has an empty eboot.bin or invalid PARAM.SFO")
            if b"VPCV00001" not in param_sfo:
                raise ValidationError("PARAM.SFO does not contain Title ID VPCV00001")

            return [
                f"archive CRCs valid; {len(names)} entries; eboot.bin {len(eboot)} bytes"
            ]

    except zipfile.BadZipFile as error:
        raise ValidationError(f"invalid VPK/ZIP archive: {error}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--assets", type=Path, help="validate the Vita client asset tree")
    group.add_argument("--vpk", type=Path, help="validate a generated VPK")
    args = parser.parse_args()

    try:
        report = validate_assets(args.assets) if args.assets else validate_vpk(args.vpk)
    except (OSError, ValidationError) as error:
        print(f"Vita package validation failed: {error}", file=sys.stderr)
        return 1

    for line in report:
        print(f"[vita-package-check] OK {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
