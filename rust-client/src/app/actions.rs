use crate::bridge::{Request, RequestId};
use serde_json::{json, Map, Value};

#[derive(Debug, Clone, PartialEq)]
pub enum Action {
    Hello { client: Option<String> },
    Ping { nonce: Option<String> },
    ConfigGet { keys: Option<Vec<String>> },
    ConfigSet { values: Map<String, Value> },
    Shutdown,
    RawRequest { method: String, params: Value },
}

impl Action {
    pub fn method(&self) -> &str {
        match self {
            Action::Hello { .. } => "app.hello",
            Action::Ping { .. } => "app.ping",
            Action::ConfigGet { .. } => "config.get",
            Action::ConfigSet { .. } => "config.set",
            Action::Shutdown => "app.shutdown",
            Action::RawRequest { method, .. } => method,
        }
    }

    pub fn params(&self) -> Value {
        match self {
            Action::Hello { client } => {
                let mut params = Map::new();
                if let Some(client) = client {
                    params.insert("client".to_string(), Value::String(client.clone()));
                }
                Value::Object(params)
            }
            Action::Ping { nonce } => {
                let mut params = Map::new();
                if let Some(nonce) = nonce {
                    params.insert("nonce".to_string(), Value::String(nonce.clone()));
                }
                Value::Object(params)
            }
            Action::ConfigGet { keys } => match keys {
                Some(keys) => json!({ "keys": keys }),
                None => json!({}),
            },
            Action::ConfigSet { values } => json!({ "values": Value::Object(values.clone()) }),
            Action::Shutdown => json!({}),
            Action::RawRequest { params, .. } => params.clone(),
        }
    }

    pub fn to_request(&self, id: RequestId) -> Request {
        Request::new(id, self.method(), self.params())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builds_minimal_params() {
        assert_eq!(Action::Hello { client: None }.params(), json!({}));
        assert_eq!(
            Action::Hello {
                client: Some("demo/0.1".into())
            }
            .params(),
            json!({"client": "demo/0.1"})
        );
        assert_eq!(Action::Ping { nonce: None }.params(), json!({}));
        assert_eq!(
            Action::Ping {
                nonce: Some("abc".into())
            }
            .params(),
            json!({"nonce": "abc"})
        );
        assert_eq!(Action::ConfigGet { keys: None }.params(), json!({}));
        assert_eq!(
            Action::ConfigGet {
                keys: Some(vec!["need_translate".into()])
            }
            .params(),
            json!({"keys": ["need_translate"]})
        );
        assert_eq!(Action::Shutdown.params(), json!({}));
        assert_eq!(
            Action::RawRequest {
                method: "state.get".into(),
                params: json!({})
            }
            .method(),
            "state.get"
        );
    }

    #[test]
    fn config_set_wraps_values() {
        let mut values = Map::new();
        values.insert("need_translate".into(), Value::Bool(true));
        let action = Action::ConfigSet { values };
        assert_eq!(action.method(), "config.set");
        assert_eq!(action.params(), json!({"values": {"need_translate": true}}));
    }
}
