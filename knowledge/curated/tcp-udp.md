---
title: TCP and UDP
source: Nexora curated notes
---

# TCP and UDP

## Overview

TCP (Transmission Control Protocol) and UDP (User Datagram Protocol) are the two main transport-layer protocols of the Internet protocol suite. Both run on top of IP and use port numbers to deliver data to the right application.

## TCP

TCP is connection-oriented: before data is exchanged, the client and server establish a connection with a three-way handshake (SYN, SYN-ACK, ACK). TCP provides reliable, ordered delivery of a byte stream. It numbers bytes with sequence numbers, uses acknowledgements and retransmits lost segments, and reorders data that arrives out of order. TCP also provides flow control, so a fast sender does not overwhelm a slow receiver, and congestion control, which reduces the sending rate when the network is congested. The minimum TCP header is 20 bytes.

TCP is used where complete and correct data matters more than latency, for example web pages over HTTP/1.1 and HTTP/2, email (SMTP, IMAP), file transfer and remote login (SSH).

## UDP

UDP is connectionless: each datagram is sent independently, with no handshake. UDP does not guarantee delivery, ordering or duplicate protection, and it has no built-in congestion control. Its header is only 8 bytes. A checksum detects corrupted datagrams.

Because it has less overhead and no retransmission delays, UDP is used where low latency matters more than perfect reliability, or where the application handles reliability itself: DNS queries, voice and video calls, live streaming, online games and DHCP. The QUIC protocol, used by HTTP/3, runs on top of UDP and implements its own reliability and congestion control.

## Speed comparison

UDP has lower protocol overhead and can deliver data with lower latency because it does not wait for connection setup or retransmissions. However, it is not accurate to say that one protocol is always faster. TCP is not always faster than UDP, and UDP is not automatically faster for every application: throughput depends on the network, packet loss and how the application handles reliability.

## Summary of differences

TCP: connection-oriented, reliable, ordered, flow and congestion control, larger header, higher overhead.
UDP: connectionless, no delivery or ordering guarantees, minimal header, lower overhead and latency.
