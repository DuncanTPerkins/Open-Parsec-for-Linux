import QtQuick

Caption {
    required property var screenData
    readonly property var feed: live.feeds[screenData.number] || {}
    readonly property bool streaming: live.online && live.guests.some(g =>
        g.connected && (screenData.number === 0 || (g.owner && Boolean(live.feeds[0].secondary))))
    // Only the worker can confirm the path that reached the encoder.
    readonly property string transport: streaming ? (feed.frame_transport || "") : ""
    visible: streaming
    compact: true
    font.bold: transport === "dma-buf"
    color: transport === "dma-buf" ? c.ok : c.dim
    text: transport === "dma-buf" ? t("DMA-BUF active") :
          transport === "system-memory" ? t("DMA-BUF off · System memory") :
          "frame_transport" in feed ? t("Checking DMA-BUF…") : t("DMA-BUF status unavailable")
}
