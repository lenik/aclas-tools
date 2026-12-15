# aclas-tools

```text
aclas [全局选项] <命令> ...
```

面向 **顶尖 Aclas** ESC/POS 无底纸标签机（LPBCCFN / LPB3X 一类）的控制工具，
结构对齐 [xprinter-tools](https://github.com/lenik/xprinter-tools)。

- 命令全局统一；型号用 **`--model`**，省略则 **USB 自动识别**
- 传输：**usblp**、**局域网 TCP :9100**、或 **CUPS** raw（`--via cups`）

```bash
aclas status
aclas discover                          # 扫描局域网 :9100
aclas --host 192.168.16.50 print --test
aclas --uri socket://192.168.16.50:9100 status
aclas list --net --probe
aclas media width
aclas print --wifi-qr 'WIFI:T:WPA;S:Home;P:secret;;' --ssid Home
```

环境变量：`ACLAS_HOST` / `ACLAS_PORT` / `ACLAS_URI`。
纸宽：`--width`，否则媒体缓存，否则默认 60 mm。LPBCCFN **不**发 Epson
**GS ( E** 探宽（固件会在纸上打印 “This command is not supported”）。

## 图片与文档

`aclas print 文件...` 将图片（png/jpg/gif/bmp/tiff/webp）和文档
（pdf/md/txt/html/docx）以 203 dpi 栅格化，按 ESC/POS **GS v 0** 发送。
省略 `--height` 为无限长度纸：按内容高度打一条，然后自动切纸
（`--post cut`，默认）。指定 `--height N` 则为定长段（分页并每页切）。
宽度为 `--width`（否则缓存 / 60 mm）。

```bash
aclas print photo.jpg --image-type portrait
aclas print notes.md --scale fit                 # 长文档自动分页（--fit-count min）
aclas print notes.md --scale fit --height 100 --font-size 10
aclas print --preview todo.md                      # PDF 预览（自动打开）
aclas print --preview -o /tmp/out todo.md          # 写出 /tmp/out_1.pdf …
```

常用选项：`--fit-count min|normal|N` 与 `--min-fill`（默认 0.62）、
`--min-font-size`（默认 6 pt）、`-l`/`-p` 方向（默认自动）、
`--sans`（默认）/`-T|--serif`/`-M|--monospace` 选择正文字体栈、
`--font-sans/--font-serif/--font-mono`（中日韩默认栈）与 `--font-family`（追加到三者的回退）、
`--font-size/--line-height`、
`--scale`、`--fit`、`--dither`、`--image-type`、`-m|--margin`（labelutils 默认 1 mm）、
`-n/--copies`、`--post cut|none`。打印文档需要 `weasyprint` 与 `python3-pymupdf`；
`--text` 仍使用打印机内置字库。
