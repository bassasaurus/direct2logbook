"""Transport policy is shared without changing message contents or backends."""
from unittest.mock import Mock, MagicMock, patch
from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase
from .delivery import send_training_email, send_training_mail, queue_training_task


class TrainingDeliveryPolicyTests(SimpleTestCase):
    def test_pdf_and_notice_messages_use_a_bounded_backend_connection(self):
        message = EmailMultiAlternatives(subject='Test', body='Signed copy', to=['test@example.test'])
        message.attach('test.pdf', b'%PDF-test', 'application/pdf')
        with patch('endorsement.delivery.get_connection') as backend:
            backend.return_value.send_messages.return_value = 1
            self.assertEqual(send_training_email(message), 1)
            backend.assert_called_once_with(timeout=15)
            backend.return_value.send_messages.assert_called_once_with([message])
        self.assertEqual(message.body, 'Signed copy')
        self.assertEqual(len(message.attachments), 1)

    def test_invitation_and_security_challenge_sends_use_the_same_timeout(self):
        with patch('endorsement.delivery.get_connection') as backend, patch('endorsement.delivery.send_mail', return_value=1) as send:
            self.assertEqual(send_training_mail('Test', 'Body', None, ['test@example.test']), 1)
            backend.assert_called_once_with(timeout=15, fail_silently=False)
            send.assert_called_once_with('Test', 'Body', None, ['test@example.test'], connection=backend.return_value)

    def test_explicit_backend_is_preserved(self):
        connection = Mock()
        connection.send_messages.return_value = 1
        message = EmailMultiAlternatives(subject='Test', body='Body', to=['test@example.test'], connection=connection)
        with patch('endorsement.delivery.get_connection') as backend:
            self.assertEqual(send_training_email(message), 1)
            backend.assert_not_called()

    def test_queue_failure_is_bounded_and_logs_no_payload_or_recipient(self):
        task = MagicMock(name='task')
        task.name = 'signature.tasks.deliver_invitation'
        task.apply_async.side_effect = OSError('private data must not appear in logs')
        with self.assertLogs('endorsement.delivery', level='WARNING') as logs:
            queue_training_task(task, args=[123])
        task.app.connection_for_write.assert_called_once_with(connect_timeout=2)
        task.apply_async.assert_called_once_with(args=[123],
            connection=task.app.connection_for_write.return_value.__enter__.return_value, retry=False, timeout=2)
        self.assertNotIn('private data', str(logs.output))
