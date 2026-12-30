// Reads the files inside an uploaded ZIP using only Node.js (no npm package).
import { inflateRawSync } from 'node:zlib'

/** Returns [{ path, text, size }], or null if the bytes are not a readable ZIP. */
export function readZip(buffer) {
  try {
    // The "end of central directory" record is at the end of every ZIP.
    const end = buffer.lastIndexOf(Buffer.from('PK\x05\x06', 'latin1'))
    if (end < 0) return null
    const count = buffer.readUInt16LE(end + 10)
    let entry = buffer.readUInt32LE(end + 16)
    const files = []
    for (let i = 0; i < count; i++) {
      const method = buffer.readUInt16LE(entry + 10)
      const packed = buffer.readUInt32LE(entry + 20)
      const nameLength = buffer.readUInt16LE(entry + 28)
      const extraLength = buffer.readUInt16LE(entry + 30)
      const commentLength = buffer.readUInt16LE(entry + 32)
      const local = buffer.readUInt32LE(entry + 42)
      const path = buffer.toString('utf8', entry + 46, entry + 46 + nameLength)
      if (!path.endsWith('/')) {
        const start = local + 30 + buffer.readUInt16LE(local + 26) + buffer.readUInt16LE(local + 28)
        const data = buffer.subarray(start, start + packed)
        const content = method === 0 ? data : inflateRawSync(data, { maxOutputLength: 10 * 1024 * 1024 })
        files.push({ path, text: content.toString('utf8'), size: content.length })
      }
      entry += 46 + nameLength + extraLength + commentLength
    }
    return files
  } catch {
    return null
  }
}
