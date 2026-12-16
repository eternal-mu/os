// EternalOS handheld LCD look: our own shader (MIT-style, no third-party code). A faint dark grid between the source pixels,
// like a handheld's screen; the picture itself is not blurred or recoloured. Used only for Game Boy and Game Boy Advance
// games when the "Handheld LCD look" setting is on.
#if defined(VERTEX)
attribute vec4 VertexCoord;
attribute vec2 TexCoord;
uniform mat4 MVPMatrix;
varying vec2 vTex;
void main() { gl_Position = MVPMatrix * VertexCoord; vTex = TexCoord; }
#elif defined(FRAGMENT)
#ifdef GL_ES
precision mediump float;
#endif
uniform sampler2D Texture;
uniform vec2 TextureSize;
varying vec2 vTex;
void main()
{
    vec2 cell = fract(vTex * TextureSize);
    float edge = min(min(cell.x, 1.0 - cell.x), min(cell.y, 1.0 - cell.y));
    float grid = smoothstep(0.0, 0.12, edge);
    vec3 c = texture2D(Texture, vTex).rgb;
    gl_FragColor = vec4(c * mix(0.82, 1.0, grid), 1.0);
}
#endif
