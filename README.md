# AI-realtime-surveillance-system

<img width="1456" height="735" alt="Gemini_Generated_Image_cy5lpycy5lpycy5l" src="https://github.com/user-attachments/assets/0e19490d-619f-42d5-bea7-ad5f18f70d02" />


An end-to-end cloud surveillance architecture that processes real-time sensor and video feeds, identifies threat events, enriches alert data using generative AI, and serves telemetry to a desktop client.

Architecture Overview
1. Generation
Multi-Modal Data Ingestion: Collects raw data streams from security cameras, proximity sensors, temperature sensors, and IoT devices.

2. Processing
Video Analytics: EC2 instances (m5.large) execute YOLO object detection on video frames via UDP and extract structured metadata.

Event Ingestion & Rules Engine: Data flows into Amazon Kinesis Data Streams (KDS). Dual EC2 instances (t3.medium) validate events against threshold rules to determine if threat conditions are met. Sub-threshold data is moved directly to S3 Archive storage.

3. Persistence & AI Enrichment
AI Reasoning Layer: Alert-level events trigger an AWS Lambda function, which queries Amazon Bedrock (Claude 3 Sonnet) to generate contextual AI explanations for detected threats.

Alert Store: Processed alerts, raw sensor data, and AI explanations are indexed in Amazon DynamoDB.

4. Extended Monitoring & Delivery Layer
Authentication: Amazon Cognito handles identity management and issues access tokens for secure client connections.

API Gateway:

REST API: Handles requests for historical alerts (DynamoDB), system health metrics (CloudWatch Alarms), and operational logs (CloudWatch Logs).

WebSocket API: Pushes real-time threat alerts and AI explanations directly to connected clients.

System Monitoring: Amazon CloudWatch monitors EC2 cluster health and gathers system logs across all processing nodes.

Client Interface: A Qt Surveillance Dashboard authenticates users via Cognito and displays real-time alert streams, system status, and detailed logs.





