import serial
import time
import re
import subprocess
import argparse
import sys
from typing import Optional, Dict

class Logger:
    """Simple logger that can write to both console and file"""
    
    def __init__(self, log_file: Optional[str] = None):
        self.log_file = log_file
        self.file_handle = None
        
        if self.log_file:
            try:
                self.file_handle = open(self.log_file, 'w', encoding='utf-8')
                self.log(f"Log file created: {self.log_file}")
                self.log("="*60)
            except Exception as e:
                print(f"Error creating log file: {e}")
                self.file_handle = None
    
    def log(self, message: str):
        """Write message to console and optionally to file"""
        print(message)
        if self.file_handle:
            self.file_handle.write(message + '\n')
            self.file_handle.flush()
    
    def close(self):
        """Close the log file if open"""
        if self.file_handle:
            self.log("="*60)
            self.log(f"Log file closed: {self.log_file}")
            self.file_handle.close()

class QuectelModem:
    """Handler for Quectel EC25/EG25-G modem operations"""

    def __init__(self, port: str = '/dev/ttyUSB2', baudrate: int = 115200,
                 timeout: int = 5, logger: Optional[Logger] = None):
        """
        Initialize modem connection
        
        Args:
            port: Serial port path
            baudrate: Communication speed
            timeout: Read timeout in seconds
            logger: Optional logger instance
        """
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.ser = None
        self.logger = logger if logger else Logger()
        
    def connect(self) -> bool:
        """Establish serial connection to modem"""
        try:
            self.ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                timeout=self.timeout,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE
            )
            time.sleep(0.5)
            return True
        except serial.SerialException as e:
            print(f"Error connecting to {self.port}: {e}")
            return False
    
    def disconnect(self):
        """Close serial connection"""
        if self.ser and self.ser.is_open:
            self.ser.close()
    
    def send_at_command(self, command: str, wait_time: float = 1.0) -> str:
        """
        Send AT command and get response
        
        Args:
            command: AT command to send
            wait_time: Time to wait for response
            
        Returns:
            Response string from modem
        """
        if not self.ser or not self.ser.is_open:
            return "ERROR: Serial port not open"
        
        try:
            self.ser.reset_input_buffer()
            cmd = f"{command}\r\n"
            self.logger.log(f"   → Sending: {cmd.strip()}")
            self.ser.write(cmd.encode())
            time.sleep(wait_time)
            
            response = ""
            while self.ser.in_waiting:
                response += self.ser.read(self.ser.in_waiting).decode(
                    'utf-8', errors='ignore'
                )
                time.sleep(0.1)
            
            self.logger.log(f"   ← Response: {response.strip()}")
            return response.strip()
        
        except Exception as e:
            error_msg = f"ERROR: {str(e)}"
            self.logger.log(f"   ✗ {error_msg}")
            return error_msg
    
    def parse_response(self, response: str, prefix: str) -> Optional[str]:
        """Extract value from AT command response"""
        lines = response.split('\n')
        for line in lines:
            if prefix in line:
                return line.strip()
        return None

class NetworkDiagnostics:
    """Network diagnostics and status checks"""
    
    def __init__(self, modem: QuectelModem, logger: Optional[Logger] = None):
        self.modem = modem
        self.results = {}
        self.logger = logger if logger else Logger()
    
    def log(self, message: str):
        """Log a message using the logger"""
        self.logger.log(message)

    def interpret_csq(self, rssi: int, ber: int) -> str:
        """Interpret CSQ signal quality values"""
        if rssi >= 20:
            quality = "Excellent"
            dbm = "≥ -73 dBm"
        elif rssi >= 15:
            quality = "Good"
            dbm = "-73 to -83 dBm"
        elif rssi >= 10:
            quality = "Fair"
            dbm = "-83 to -93 dBm"
        elif rssi >= 5:
            quality = "Poor"
            dbm = "-93 to -103 dBm"
        elif rssi == 99:
            quality = "Unknown"
            dbm = "Not known/detectable"
        else:
            quality = "No Signal"
            dbm = "< -103 dBm"
        
        ber_status = "not known/detectable" if ber == 99 else f"{ber}"
        return f"   📶 Signal Quality: {quality} (RSSI: {rssi}, {dbm})\n   📊 BER: {ber_status}"

    def interpret_qcsq(self, response: str) -> str:
        """Interpret QCSQ extended signal quality"""
        if "+QCSQ:" in response:
            # Example: +QCSQ: "LTE",55,-85,185,-11
            match = re.search(r'\+QCSQ:\s*"(\w+)",(-?\d+),(-?\d+),(-?\d+),(-?\d+)', response)
            if match:
                net_type, rssi, rsrp, sinr, rsrq = match.groups()
                rsrp_val = int(rsrp)
                sinr_val = int(sinr)
                
                if rsrp_val >= -90 and sinr_val >= 10:
                    quality = "Good"
                elif rsrp_val >= -100:
                    quality = "Fair"
                else:
                    quality = "Poor"
                
                return (f"   📡 Network: {net_type}\n"
                        f"   📊 Signal: {quality}\n"
                        f"   • RSSI: {rssi} dBm\n"
                        f"   • RSRP: {rsrp} dBm (Reference Signal Received Power)\n"
                        f"   • SINR: {sinr} dB (Signal to Interference + Noise Ratio)\n"
                        f"   • RSRQ: {rsrq} dB (Reference Signal Received Quality)")
        return ""

    def run_all_commands(self):
        """Run all the AT commands in sequence and output results"""
        
        commands = [
            ("AT", "Basic connectivity check"), 
            ("ATI", "Request product identification (modem info)"), 
            ("AT+QGMR", "Request modem firmware version"), 
            ("AT+CPIN?", "Check SIM card status (PIN required or not)"), 
            ("AT+CPAS", "Check modem activity status"), 
            ("AT+CFUN?", "Check current functionality level of modem"), 
            ("AT+COPS?", "Query network operator registration status"), 
            ("AT+QCFG=\"usbnet\"", "Enable USB networking configuration"), 
            ("AT+QCFG=\"band\"", "Query supported bands"), 
            ("AT+CREG?", "Check network registration status (GSM/UMTS)"), 
            ("AT+CGDCONT?", "Query current PDP context settings"), 
            ("AT+CSQ", "Check signal strength (RSSI and BER)"), 
            ("AT+CGATT?", "Check PDP context attachment status (internet connectivity)"), 
            ("AT+QCFG=\"nwscanseq\"", "Query network scan sequence configuration"), 
            ("AT+QCFG=\"nwscanmode\"", "Query network scan mode (automatic/manual)"), 
            ("AT+QCSQ", "Check extended signal quality for LTE network"), 
            ("AT+QNWINFO", "Query detailed network information (e.g., LTE bands, status)"),
            ("AT+QENG=\"servingcell\"", "Query serving cell information (MCC, MNC, Cell ID, signal)"),
        ]
        
        # Loop through commands and execute them
        for i, (command, reason) in enumerate(commands, 1):
            self.log(f"\n{str(i)}. {command} ||| {reason}")
            
            response = self.modem.send_at_command(command, wait_time=2.0)
            
            # Interpret specific responses
            if command == "AT+CSQ" and "+CSQ:" in response:
                match = re.search(r'\+CSQ:\s*(\d+),(\d+)', response)
                if match:
                    rssi, ber = int(match.group(1)), int(match.group(2))
                    self.log(self.interpret_csq(rssi, ber))
            
            elif command == "AT+QCSQ":
                interpretation = self.interpret_qcsq(response)
                if interpretation:
                    self.log(interpretation)
            
            elif command == "AT+QENG=\"servingcell\"" and "+QENG:" in response:
                self.log("   📡 Serving Cell Information:")
                if "LTE" in response:
                    self.log("   • Network Type: LTE")
                elif "WCDMA" in response:
                    self.log("   • Network Type: WCDMA")
                elif "GSM" in response:
                    self.log("   • Network Type: GSM")
            
            elif "+COPS:" in response:
                # Parse network list
                networks = re.findall(r'\((\d+),"([^"]+)","([^"]+)","(\d+)",(\d+)\)', response)
                if networks:
                    self.log(f"   🌐 Found {len(networks)} available network(s):")
                    for status, long_name, short_name, numeric, tech in networks:
                        status_map = {
                            "0": "Unknown", "1": "Available", 
                            "2": "Current", "3": "Forbidden"
                        }
                        tech_map = {
                            "0": "GSM", "2": "UTRAN", 
                            "7": "E-UTRAN (LTE)"
                        }
                        self.log(f"   • {long_name} ({short_name}) - {numeric}")
                        self.log(f"     Status: {status_map.get(status, status)}, "
                                f"Tech: {tech_map.get(tech, tech)}")
        
        # Run additional diagnostic commands at the end
        self.run_diagnostics()

    def run_command(self, cmd: list, description: str = ""):
        """Run a system command and log its output"""
        try:
            if description:
                self.log(f"\n{description}")
            result = subprocess.run(
                cmd, 
                capture_output=True, 
                text=True, 
                timeout=30
            )
            if result.stdout:
                self.log(result.stdout)
            if result.stderr:
                self.log(f"   stderr: {result.stderr}")
            if result.returncode != 0:
                self.log(f"   Exit code: {result.returncode}")
        except subprocess.TimeoutExpired:
            self.log(f"   ⚠ Command timed out: {' '.join(cmd)}")
        except FileNotFoundError:
            self.log(f"   ⚠ Command not found: {cmd[0]}")
        except Exception as e:
            self.log(f"   ✗ Error running command: {e}")

    def run_diagnostics(self):
        """Run additional diagnostic commands (system commands)"""
        
        self.log("\n" + "="*60)
        self.log("USB Device Info")
        self.log("="*60)
        # Run lsusb and lsusb -t
        self.run_command(["lsusb"], "Running lsusb:")
        self.run_command(["lsusb", "-t"], "Running lsusb -t:")
        
        self.log("\n" + "="*60)
        self.log("Network Diagnostics")
        self.log("="*60)
        # Run network diagnostics
        self.run_command(
            ["ping", "-I", "usb0", "-c", "4", "google.com"],
            "1. Running ping to google.com (via usb0):"
        )

        self.run_command(
            ["ifconfig", "usb0"],
            "2. Running ifconfig on usb0:"
        )

        self.run_command(
            ["route", "-n"],
            "3. Running route -n:"
        )

        self.run_command(
            ["ip", "addr", "show", "usb0"],
            "4. Running ip addr show usb0:"
        )

        self.run_command(
            ["ping", "-I", "usb0", "-c", "5", "sixfab.com"],
            "5. Running ping on usb0 interface to sixfab.com:"
        )

# Main entry point with command-line arguments
def main():
    """Main function with argument parsing"""
    parser = argparse.ArgumentParser(
        description='Quectel Modem Diagnostic Tool',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python quectel_v4.py                          # Run diagnostics with console output
  python quectel_v4.py -w output.log            # Write logs to output.log file
  python quectel_v4.py -p /dev/ttyUSB0 -w log.txt  # Custom port with log file
        '''
    )
    
    parser.add_argument(
        '-w', '--write',
        dest='log_file',
        type=str,
        help='Write logs to specified file (e.g., -w log_file_name.log)'
    )
    
    parser.add_argument(
        '-p', '--port',
        dest='port',
        type=str,
        default='/dev/ttyUSB2',
        help='Serial port path (default: /dev/ttyUSB2)'
    )
    
    parser.add_argument(
        '-b', '--baudrate',
        dest='baudrate',
        type=int,
        default=115200,
        help='Baudrate (default: 115200)'
    )
    
    args = parser.parse_args()
    
    # Create logger
    logger = Logger(log_file=args.log_file)
    
    try:
        # Create modem instance with logger
        logger.log(f"Connecting to modem on {args.port} at {args.baudrate} baud...")
        modem = QuectelModem(port=args.port, baudrate=args.baudrate, logger=logger)
        
        # Create diagnostics instance with logger
        diagnostics = NetworkDiagnostics(modem, logger=logger)
        
        if modem.connect():
            logger.log("✓ Modem connected successfully\n")
            diagnostics.run_all_commands()
            modem.disconnect()
            logger.log("\n✓ Diagnostics completed successfully")
        else:
            logger.log("✗ Failed to connect to the modem")
            sys.exit(1)
    
    except KeyboardInterrupt:
        logger.log("\n\n⚠ Interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.log(f"\n✗ Error: {e}")
        sys.exit(1)
    finally:
        logger.close()

if __name__ == "__main__":
    main()

