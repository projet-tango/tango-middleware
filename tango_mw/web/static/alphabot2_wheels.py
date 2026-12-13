#!/usr/bin/env python3
"""Raw wheel commands -> motors, for a Waveshare AlphaBot2-Pi. No control logic on the robot.

Unlike alphabot2_bridge.py, which turns a cmd_vel (m/s, rad/s) into PWM with parameters calibrated by hand
(wheel separation, max speed, minimal duty), this node only APPLIES what it receives:

    topic  'wheels'  std_msgs/msg/Float64MultiArray  data = [left, right]

each value in [-1, 1] is a signed duty cycle: 1.0 = full power forward, -0.5 = half power backward,
0 = stop. Nothing else: no kinematics, no dead zone, no speed scale, no inversion of a wheel.

Everything that depends on the robot lives in the Tango middleware, with its output set to
type `wheels` and topic `/{name}/wheels`: the controller computes a body command (m/s, rad/s), and the
robot's calibration -- measured automatically with the camera -- turns it into [left, right]: gain,
dead zone (straight and turning in place), wheel base, left/right imbalance, and a wheel wired backwards.
Any differential robot that runs a node like this one can thus be plugged in and calibrated the same way.

Run it in the namespace that is the robot's name in the middleware, here alphabot2:

    python3 alphabot2_wheels.py --ros-args -r __ns:=/alphabot2

For the middleware's ROS discovery, which looks for /{name}/cmd_vel by default, either set its template to
/{name}/wheels, or remap here: `-r wheels:=cmd_vel` (the Float64MultiArray type marks it as `wheels`).

Safety stays on the robot: the motors stop when no command arrived for 'watchdog' seconds, and on exit.
Pins are the BCM numbers of Waveshare's AlphaBot2.py demo: A drives the left wheel, B the right one.
"""

import math
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from std_msgs.msg import Float64MultiArray

import RPi.GPIO as GPIO  # on a Pi 5, or Ubuntu 24.04: `pip install rpi-lgpio`, a drop-in replacement


class AlphaBot2Wheels(Node):

    def __init__(self):
        super().__init__('alphabot2_wheels')
        param = lambda name, default: self.declare_parameter(name, default).value
        self.ain1, self.ain2, self.ena = param('ain1', 12), param('ain2', 13), param('ena', 6)
        self.bin1, self.bin2, self.enb = param('bin1', 20), param('bin2', 21), param('enb', 26)
        pwm_frequency = param('pwm_frequency', 500)
        self.watchdog = param('watchdog', 0.5)  # s without command before stopping

        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in (self.ain1, self.ain2, self.ena, self.bin1, self.bin2, self.enb):
            try:
                GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)  # motors off from the start
            except Exception as e:
                raise SystemExit(
                    f'cannot drive GPIO{pin} ({e}). Another process holds it: is another bridge, or '
                    f'alphabot2_duty_test.py, running? `gpioinfo` on the Pi names who uses each line. In a '
                    f'container, also check that the right /dev/gpiochip* is passed (RPI_LGPIO_CHIP picks it).')
        self.pwm_left = GPIO.PWM(self.ena, pwm_frequency)
        self.pwm_right = GPIO.PWM(self.enb, pwm_frequency)
        self.pwm_left.start(0)
        self.pwm_right.start(0)

        self.create_subscription(Float64MultiArray, 'wheels', self.on_command,
                                 QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self.last_command = None
        self.create_timer(0.1, self.check_watchdog)
        self.get_logger().info(f'listening on {self.get_namespace().rstrip("/")}/wheels: [left, right] in [-1, 1]')

    def on_command(self, msg: Float64MultiArray):
        if len(msg.data) < 2:
            self.get_logger().warn(f'expected [left, right], got {list(msg.data)}: ignored')
            return
        self.set_wheel(msg.data[0], self.ain1, self.ain2, self.pwm_left)
        self.set_wheel(msg.data[1], self.bin1, self.bin2, self.pwm_right)
        self.last_command = time.monotonic()

    @staticmethod
    def set_wheel(u, in1, in2, pwm):
        if not math.isfinite(u):
            u = 0.0
        u = max(-1.0, min(1.0, u))
        forward = u >= 0
        GPIO.output(in1, GPIO.LOW if forward else GPIO.HIGH)
        GPIO.output(in2, GPIO.HIGH if forward else GPIO.LOW)
        pwm.ChangeDutyCycle(abs(u) * 100.0)

    def stop(self):
        self.pwm_left.ChangeDutyCycle(0)
        self.pwm_right.ChangeDutyCycle(0)

    def check_watchdog(self):
        if self.last_command is not None and time.monotonic() - self.last_command > self.watchdog:
            self.stop()
            self.last_command = None
            self.get_logger().info('no command for %.1f s: stopped' % self.watchdog)


def main():
    rclpy.init()
    node = AlphaBot2Wheels()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        # Drop the PWM objects BEFORE cleanup: rpi-lgpio stops them again when they are garbage collected,
        # which fails noisily once cleanup has closed the chip
        node.pwm_left = node.pwm_right = None
        GPIO.cleanup()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
