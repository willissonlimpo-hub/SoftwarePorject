pub mod client;
pub mod protocol;

pub use client::{BridgeClient, BridgeConfig, BridgeEvent, ExitInfo, NoopNotifier, Notifier};
pub use protocol::{
    parse_incoming, BridgeError, Event, IncomingMessage, Request, RequestId, Response, State,
    PROTOCOL_VERSION,
};
