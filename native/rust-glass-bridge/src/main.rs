//! Persistent GPU material renderer for the existing, fully functional Qt UI.
//! Framed stdin/stdout carry JSON metadata followed by tightly packed RGBA.
use std::io::{self, Read, Write};
use rust_glass::{headless::Headless, prelude::*};
use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
struct Node { id: u64, x: f32, y: f32, w: f32, h: f32, radius: f32,
    clip: [f32; 4], kind: String }
#[derive(Deserialize)]
struct Request { id: u64, width: u32, height: u32, dpr: f32, dark: bool,
    background_bytes: usize, nodes: Vec<Node> }
#[derive(Serialize)]
struct Reply { id: u64, width: u32, height: u32, bytes: usize,
    engine: &'static str, adapter: String, render_ms: f64, error: Option<String> }
struct Scene { request: Request, image: ImageId }
impl App for Scene {
    fn update(&mut self, ctx: &mut Context, _: &FrameInfo) {
        ctx.theme.dark = self.request.dark;
        ctx.theme.glass_tint = 0.35;
        ctx.theme.adaptive = false;
        ctx.theme.reduce_motion = true; // Qt owns animation; no duplicate clock.
        let screen = ctx.screen;
        ctx.background().image(screen, 0.0, self.image, rect(0.0, 0.0, 1.0, 1.0), Color::WHITE);
        // Retain insertion order: each control samples its actual parent glass.
        let layer = ctx.layer(Id::new("qt-material-scene"), Order::Content);
        for node in &self.request.nodes {
            let mut material = if node.kind == "panel" { Material::THICK } else { Material::REGULAR };
            if node.kind == "field" { material.blur = 6.0; material.refraction = 14.0; }
            let bounds = rect(node.x, node.y, node.w, node.h);
            let corner = if node.radius >= node.h.min(node.w) * 0.45 { Corner::Capsule }
                else { Corner::Radius(node.radius) };
            let mut glass = Glass::new(bounds, corner, material);
            ctx.prepare_glass(Id::new(node.id), &mut glass, false);
            // This bridge renders on demand, so do not leave a theme spring
            // halfway through its transition waiting for an idle frame.
            glass.darkness = if self.request.dark { 1.0 } else { 0.0 };
            let [x,y,w,h] = node.clip;
            ctx.painter(layer, rect(x,y,w,h)).glass(&glass);
        }
    }
}
fn reply(out: &mut impl Write, metadata: &Reply, pixels: &[u8]) -> io::Result<()> {
    let json = serde_json::to_vec(metadata)?;
    out.write_all(&(json.len() as u32).to_le_bytes())?;
    out.write_all(&json)?;
    out.write_all(pixels)?;
    out.flush()
}
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut host: Option<Headless> = None;
    let mut size = (0,0,0);
    let mut old_image = None;
    loop {
        let mut len = [0u8;4];
        if let Err(error) = input.read_exact(&mut len) {
            if error.kind() == io::ErrorKind::UnexpectedEof { break; }
            return Err(error.into());
        }
        let n = u32::from_le_bytes(len) as usize;
        if n > 2_000_000 { return Err("metadata too large".into()); }
        let mut json = vec![0u8;n]; input.read_exact(&mut json)?;
        let request: Request = serde_json::from_slice(&json)?;
        if request.width == 0 || request.height == 0 || request.width > 8192 || request.height > 8192
            || !request.dpr.is_finite() || !(0.5..=4.0).contains(&request.dpr)
            || request.background_bytes != request.width as usize * request.height as usize * 4
            || request.nodes.len() > 2048 { return Err("invalid scene dimensions".into()); }
        let mut bg = vec![0u8;request.background_bytes]; input.read_exact(&mut bg)?;
        let key = (request.width,request.height,request.dpr.to_bits());
        let started = std::time::Instant::now();
        let id = request.id;
        if host.is_none() || key != size {
            match Headless::new(request.width,request.height,request.dpr) {
                Ok(h) => { host=Some(h);size=key;old_image=None; },
                Err(error) => {
                    reply(&mut output, &Reply {id,width:0,height:0,bytes:0,engine:"rust-glass/0.4.0",
                        adapter:String::new(),render_ms:0.0,error:Some(error)}, &[])?;
                    continue;
                }
            }
        }
        let h = host.as_mut().unwrap();
        if let Some(image) = old_image { h.ctx.remove_image(image); }
        let image = h.ctx.add_image(request.width,request.height,bg);
        old_image=Some(image);
        let mut scene = Scene { request, image };
        h.step(&mut scene,1.0/60.0,&[]);
        let pixels = h.pixels();
        reply(&mut output,&Reply {id,width:size.0,height:size.1,bytes:pixels.len(),
            engine:"rust-glass/0.4.0",adapter:h.describe(),render_ms:started.elapsed().as_secs_f64()*1000.0,
            error:None},&pixels)?;
    }
    Ok(())
}
